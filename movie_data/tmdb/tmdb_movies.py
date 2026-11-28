"""TMDB discovery, production-country filtering and movie fields."""
import json
from datetime import date, timedelta

from tmdb_client import valid_id


def discover_window(client, first, last):
    """Visit every page; split windows that exceed TMDB's 500-page limit.

    No origin-country restriction is applied here: origin country and production
    country are different fields. All candidates need a production-country check
    so that international co-productions are not silently omitted.
    """
    params = {
        'primary_release_date.gte': first.isoformat(),
        'primary_release_date.lte': last.isoformat(),
        'include_adult': 'false', 'include_video': 'true',
        'language': 'en-US', 'sort_by': 'primary_release_date.asc',
    }
    def fetch_page(page):
        response = client.get('discover/movie', page=page, **params)
        if response is None:
            raise RuntimeError(f'Missing discovery page {page}')
        return response

    data = fetch_page(1)
    if data['total_pages'] > 500 or data['total_results'] > 10000:
        if first == last:
            raise RuntimeError(f'API pagination limit exceeded on {first}; refusing a truncated export')
        middle = first + (last - first) // 2
        return (discover_window(client, first, middle)
                + discover_window(client, middle + timedelta(days=1), last))
    records = list(data['results'])

    for page in range(2, data['total_pages'] + 1):
        records.extend(fetch_page(page)['results'])
    return records


def production_codes(movie):
    return sorted({country['iso_3166_1'] for country in movie.get('production_countries', [])
                   if country.get('iso_3166_1')})


def normalize(movie, first, last, countries):
    """Keep missing overviews; let later LLM processing handle them explicitly."""
    if movie is None:
        return None, 'movie_not_found'
    if not valid_id(movie.get('id')):
        return None, 'invalid_movie_id'
    try:
        released = date.fromisoformat(movie.get('release_date') or '')
    except ValueError:
        return None, 'missing_or_invalid_release_date'
    if not first <= released <= last:
        return None, 'outside_date_range'
    if not set(production_codes(movie)).intersection(countries):
        return None, 'production_country_not_matched'
    votes = movie.get('vote_count')
    return {
        'tmdb_id': int(movie['id']),
        'title': movie.get('title') or movie.get('original_title') or '',
        'release_date': released.isoformat(),
        'runtime_minutes': movie.get('runtime') or None,
        'tmdb_rating': movie.get('vote_average') if votes else None,
        'vote_count': votes,
        'genres_json': json.dumps(sorted({g['name'] for g in movie.get('genres', [])
                                         if g.get('name')}), ensure_ascii=False),
        'overview': movie.get('overview') or '',
    }, None
