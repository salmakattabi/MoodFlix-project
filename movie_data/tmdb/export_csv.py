#!/usr/bin/env python3
"""Export all TMDB US/GB productions in a date range with plot overviews."""
import argparse
import csv
import fcntl
import json
import signal
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from tmdb_movies import discover_window, normalize, production_codes
from tmdb_client import Client, ROOT, atomic_json, load_token, valid_id

COLUMNS = ['tmdb_id', 'title', 'release_date', 'runtime_minutes',
           'tmdb_rating', 'vote_count', 'genres_json', 'overview']


def date_windows(first, last):
    """Yield complete or clipped calendar months, newest month first."""
    windows = []
    cursor = first
    while cursor <= last:
        next_month = date(cursor.year + (cursor.month == 12), cursor.month % 12 + 1, 1)
        end = min(last, next_month - timedelta(days=1))
        windows.append((cursor, end))
        cursor = end + timedelta(days=1)
    return reversed(windows)


# Replay daily releases after the historical export ends.
def fetch_detail(client, cache, identifier, refresh):
    path = cache / 'movies' / f'{identifier}.json'
    if path.is_file() and not refresh:
        movie = json.loads(path.read_text())
    else:
        # Cast and crew are not needed for the requested eight-column schema.
        movie = client.get(f'movie/{identifier}', language='en-US')
        atomic_json(path, movie)
    if movie and valid_id(movie.get('id')) and int(movie['id']) != identifier:
        raise RuntimeError(f'Movie ID mismatch for {identifier}')
    return movie


def publish(args, accepted, provenance, rejected, seen_count, covered, total, complete):
    args.output.mkdir(parents=True, exist_ok=True)
    suffix = '' if complete else '_preview'
    name = f'tmdb_us_uk_{args.start_date}_{args.end_date}{suffix}'
    target = args.output / f'{name}.csv'
    temporary = target.with_suffix('.csv.tmp')
    ordered = sorted(accepted.values(), key=lambda r: (r['release_date'], r['tmdb_id']))
    with temporary.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(ordered)
    temporary.replace(target)
    report = {
        'built_at_utc': datetime.now(timezone.utc).isoformat(),
        'source': 'TMDB API', 'complete': complete,
        'date_range': [args.start_date.isoformat(), args.end_date.isoformat()],
        'country_rule': 'production_countries contains US or GB; international co-productions included',
        'countries': args.countries, 'row_limit': None,
        'discovery_scope': 'All countries; all API pages per month, subdivided if necessary; no origin/language/rating/vote/adult/video filter',
        'completed_months': covered, 'total_months': total,
        'discovered_unique_ids': seen_count, 'exported_movies': len(ordered),
        'columns': COLUMNS, 'rejected': dict(rejected),
        'movies_without_overview': sum(not r['overview'].strip() for r in ordered),
        'movies_without_title': sum(not r['title'].strip() for r in ordered),
        'movies_without_rating': sum(r['tmdb_rating'] is None for r in ordered),
        'movies_by_year': dict(sorted(Counter(r['release_date'][:4] for r in ordered).items())),
        'overview_language': 'en-US requested; missing text remains blank; language not independently verified',
        'rating_source': 'TMDB; not IMDb',
        'scope_note': 'Complete means all discovered dated movie records processed at extraction time; TMDB metadata may be incomplete or change; includes shorts and other TMDB movie records; not proof of regional viewing availability',
        'attribution': 'This product uses the TMDB API but is not endorsed or certified by TMDB.',
    }
    atomic_json(target.with_suffix('.quality.json'), report)
    # Keep country evidence outside the eight-column CSV for auditability.
    atomic_json(target.with_suffix('.countries.json'), provenance)
    return target


def run(args):
    args.cache.mkdir(parents=True, exist_ok=True)
    progress_path = args.cache / 'progress.json'
    with (args.cache / '.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('Another TMDB export is running') from None
        client = Client(load_token())
        accepted, provenance, seen = {}, {}, set()
        rejected = Counter()
        windows = list(date_windows(args.start_date, args.end_date))
        covered = []
        countries = set(args.countries)
        processed = 0
        try:
            for first, last in windows:
                month = first.strftime('%Y-%m')
                progress = {'state': 'discovering', 'month': month, 'complete': False,
                            'exported': len(accepted), 'processed': processed,
                            'completed_months': len(covered), 'total_months': len(windows)}
                atomic_json(progress_path, progress)
                # Reuse earlier full-month snapshots with identical query semantics.
                full_month = first.day == 1 and (last + timedelta(days=1)).day == 1
                legacy = args.cache / 'discovery' / f'{month}.json'
                path = args.cache / 'all_productions' / f'{first}_{last}.json'
                if not args.refresh and path.is_file():
                    records = json.loads(path.read_text())
                elif not args.refresh and full_month and legacy.is_file():
                    records = json.loads(legacy.read_text())
                    atomic_json(path, records)
                else:
                    records = discover_window(client, first, last)
                    atomic_json(path, records)
                identifiers = []
                for movie in records:
                    if not valid_id(movie.get('id')):
                        rejected['invalid_discovery_id'] += 1
                        continue
                    identifier = int(movie['id'])
                    if identifier not in seen:
                        identifiers.append(identifier)
                        seen.add(identifier)
                print(f'{month}: discovered {len(identifiers):,} new candidates', flush=True)
                with ThreadPoolExecutor(max_workers=args.workers) as pool:
                    for offset in range(0, len(identifiers), 250):
                        batch = identifiers[offset:offset + 250]
                        details = pool.map(lambda i: fetch_detail(client, args.cache, i, args.refresh), batch)
                        for identifier, movie in zip(batch, details):
                            record, reason = normalize(movie, args.start_date, args.end_date, countries)
                            if record:
                                accepted[identifier] = record
                                provenance[str(identifier)] = production_codes(movie)
                            else:
                                rejected[reason] += 1
                            processed += 1
                        progress.update(state='fetching_details', processed=processed,
                                        discovered=len(seen), exported=len(accepted),
                                        updated_at_utc=datetime.now(timezone.utc).isoformat())
                        atomic_json(progress_path, progress)
                        if offset == 0 or processed // 5000 != (processed - len(batch)) // 5000:
                            publish(args, accepted, provenance, rejected, len(seen), covered, len(windows), False)
                        print(f'Processed {processed:,}; retained {len(accepted):,} US/GB productions', flush=True)
                covered.append(month)
                publish(args, accepted, provenance, rejected, len(seen), covered, len(windows), False)
            if not accepted:
                raise RuntimeError('No matching movies found; final export was not replaced')
            target = publish(args, accepted, provenance, rejected, len(seen), covered, len(windows), True)
            atomic_json(progress_path, {'state': 'complete', 'complete': True,
                        'exported': len(accepted), 'processed': processed, 'path': str(target)})
            print(f'CSV ready: {target}', flush=True)
            return target
        except BaseException as error:
            if accepted:
                publish(args, accepted, provenance, rejected, len(seen), covered, len(windows), False)
            atomic_json(progress_path, {'state': 'stopped' if isinstance(error, KeyboardInterrupt) else 'failed',
                        'complete': False, 'exported': len(accepted), 'processed': processed,
                        'completed_months': covered, 'total_months': len(windows),
                        'error_type': type(error).__name__})
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--start-date', type=date.fromisoformat, default=date(2010, 1, 1))
    parser.add_argument('--end-date', type=date.fromisoformat, default=date(2026, 9, 30))
    parser.add_argument('--countries', nargs='+', default=['US', 'GB'])
    parser.add_argument('--cache', type=Path, default=ROOT / 'cache')
    parser.add_argument('--output', type=Path, default=ROOT / 'output')
    parser.add_argument('--workers', type=int, default=12)
    parser.add_argument('--refresh', action='store_true')
    args = parser.parse_args()
    if args.start_date > args.end_date or args.workers < 1:
        parser.error('Invalid date range or worker count')
    def stop_export(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop_export)
    try:
        run(args)
    except KeyboardInterrupt:
        parser.exit(130, 'Export stopped; cached responses and partial output were preserved.\n')
    except (RuntimeError, OSError, ValueError) as error:
        parser.exit(1, f'Export failed: {error}\n')


if __name__ == '__main__':
    main()
