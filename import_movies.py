"""Import movies: default 100 rows; pass --limit 0 for the full CSV."""
import argparse
import csv
import gzip
import json
import os
from itertools import islice
from pathlib import Path

from dotenv import load_dotenv
from pymongo import MongoClient, UpdateOne

ROOT = Path(__file__).resolve().parent
DEFAULT_CSV = ROOT / 'movie_data/tmdb/output/tmdb_us_uk_2010-01-01_2026-09-30.csv'
if not DEFAULT_CSV.exists():
    DEFAULT_CSV = ROOT / 'movie_data/tmdb_us_uk_2010-01-01_2026-09-30.csv.gz'
COLUMNS = ['tmdb_id', 'title', 'release_date', 'runtime_minutes',
           'tmdb_rating', 'vote_count', 'genres_json', 'overview']


def convert(row):
    movie_id = int(row['tmdb_id'])
    if movie_id <= 0:
        raise ValueError('tmdb_id must be positive')
    genres = json.loads(row['genres_json'])
    if not isinstance(genres, list) or not all(isinstance(g, str) for g in genres):
        raise ValueError('genres_json must be an array of strings')
    return {
        'tmdb_id': movie_id,
        'title': row['title'].strip(),
        'release_date': row['release_date'].strip(),
        'runtime_minutes': int(row['runtime_minutes']) if row['runtime_minutes'].strip() else None,
        'tmdb_rating': float(row['tmdb_rating']) if row['tmdb_rating'].strip() else None,
        'vote_count': int(row['vote_count']) if row['vote_count'].strip() else None,
        'genres': genres,
        'overview': row['overview'].strip() or None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--csv', type=Path, default=DEFAULT_CSV)
    parser.add_argument('--limit', type=int, default=100)
    args = parser.parse_args()
    if args.limit < 0:
        parser.error('--limit must be nonnegative')
    load_dotenv(ROOT / '.env')
    user, password = os.getenv('MONGO_USER'), os.getenv('MONGO_PASSWORD')
    if not user or not password:
        raise ValueError('Set MONGO_USER and MONGO_PASSWORD in the project .env')

    # Validate selected rows before writing to MongoDB.
    opener = gzip.open if args.csv.suffix == '.gz' else open
    movies = {}
    with opener(args.csv, 'rt', encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != COLUMNS:
            raise ValueError(f'Unexpected CSV columns: {reader.fieldnames}')
        for row in islice(reader, args.limit or None):
            movie = convert(row)
            if movie['tmdb_id'] in movies:
                raise ValueError(f"Duplicate source ID: {movie['tmdb_id']}")
            movies[movie['tmdb_id']] = movie
    movies = list(movies.values())

    with MongoClient('mongodb://127.0.0.1:27019', username=user,
                     password=password, authSource='admin',
                     serverSelectionTimeoutMS=5000) as client:
        db = client['moodflix']
        collection = db['movies']
        collection.create_index('tmdb_id', unique=True)
        inserted = matched = modified = 0
        for start in range(0, len(movies), 1000):
            batch = movies[start:start + 1000]
            # Only update source fields, preserving any additional fields.
            result = collection.bulk_write([
                UpdateOne({'tmdb_id': m['tmdb_id']}, {'$set': m}, upsert=True)
                for m in batch
            ], ordered=True)
            inserted += result.upserted_count
            matched += result.matched_count
            modified += result.modified_count
        # Verify only imported fields; existing labels may also be present.
        verified = 0
        for start in range(0, len(movies), 1000):
            expected = {m['tmdb_id']: m for m in movies[start:start + 1000]}
            projection = {key: 1 for key in next(iter(expected.values()))}
            projection['_id'] = 0
            for stored in collection.find({'tmdb_id': {'$in': list(expected)}}, projection):
                verified += stored == expected[stored['tmdb_id']]
        if verified != len(movies):
            raise RuntimeError(f'Verification failed: {verified}/{len(movies)}')
        stats = db.command('dbStats', scale=1024 * 1024)
        print(json.dumps({
            'processed': len(movies), 'inserted': inserted,
            'matched': matched, 'modified': modified,
            'verified': verified,
            'movies_in_database': collection.count_documents({}),
            'database_data_mb': round(stats['dataSize'], 3),
            'database_indexes_mb': round(stats['indexSize'], 3),
        }, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
