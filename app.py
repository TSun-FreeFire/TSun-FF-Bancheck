from flask import Flask, request, Response, render_template, g
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import json
import datetime
import os
import logging
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

app = Flask(__name__)


def configure_logging():
    logging.basicConfig(level=logging.INFO, format='%(message)s')
    logging.getLogger('werkzeug').setLevel(logging.WARNING)
    return logging.getLogger('tsun-bancheck')


logger = configure_logging()
try:
    from waitress import serve
except ImportError:
    serve = None

# Configure requests session with retry strategy
def create_retry_session(
    retries=3,
    backoff_factor=0.5,
    status_forcelist=(500, 502, 503, 504),
):
    """
    Create a requests session with automatic retry on failures
    """
    session = requests.Session()
    retry = Retry(
        total=retries,
        read=retries,
        connect=retries,
        backoff_factor=backoff_factor,
        status_forcelist=status_forcelist,
        allowed_methods=["GET", "POST"],
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount('http://', adapter)
    session.mount('https://', adapter)
    return session


@app.before_request
def start_request_timer():
    g.request_started_at = time.perf_counter()


@app.after_request
def log_request(response):
    if request.path in {'/favicon.ico'} or request.path.startswith('/static/'):
        return response

    started_at = getattr(g, 'request_started_at', None)
    elapsed_ms = ((time.perf_counter() - started_at) * 1000) if started_at else 0.0
    logger.info(f"HTTP  | {request.method} {request.path} -> {response.status_code} ({elapsed_ms:.1f}ms)")
    return response

@app.route('/')
def index():
    return render_template('index.html', active_page='home')

@app.route('/docs')
def docs():
    return render_template('index.html', active_page='docs')



UPSTREAM_TIMEOUT = float(os.getenv('UPSTREAM_TIMEOUT', '12'))
_UPSTREAM_POOL = ThreadPoolExecutor(max_workers=8)


def _fetch_json(url):
    """One upstream GET, no retries: a dead upstream must not hang the page."""
    session = create_retry_session(retries=0)
    response = session.get(
        url,
        timeout=UPSTREAM_TIMEOUT,
        headers={
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Accept': 'application/json',
        },
    )
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict):
        raise ValueError("Upstream returned non-object JSON")
    return data


def get_combined_data(uid, ban_key=None):
    if ban_key is None:
        ban_key = os.getenv('BAN_KEY', 'saeed')

    namecheck_url = f"https://infoxvisits.tsunxkittens.app/info/{uid}"
    bancheck_url = f"https://bancheckapi.tsunstudio.me/bancheck?key={ban_key}&uid={uid}"

    combined_data = {
        "nickname": None,
        "uid": uid,
        "AccountLevel": None,
        "region": None,
        "AccountLastLogin": None,
        "status": None,
        "is_banned": None,
        "credits": None,
        "error": None
    }

    # Both upstreams in parallel with a hard deadline. Sequential calls with
    # retries took over a minute for unregistered UIDs.
    results = {}
    pool = _UPSTREAM_POOL
    futures = {
        "namecheck": pool.submit(_fetch_json, namecheck_url),
        "bancheck": pool.submit(_fetch_json, bancheck_url),
    }
    deadline = time.monotonic() + UPSTREAM_TIMEOUT + 2
    for name, future in futures.items():
        try:
            results[name] = future.result(
                timeout=max(0.1, deadline - time.monotonic())
            )
        except FuturesTimeout:
            logger.warning(f"{name.upper()} | timeout | uid={uid}")
            results[name] = None
        except Exception as e:
            logger.warning(f"{name.upper()} | error | uid={uid} | {e}")
            results[name] = None
    # Shared bounded pool: stuck calls die on their own timeout and cannot
    # accumulate unbounded threads across lookups.

    namecheck_data = results.get("namecheck") or {}
    account_info = namecheck_data.get("AccountInfo", {})
    if not isinstance(account_info, dict):
        account_info = {}
    combined_data["nickname"] = account_info.get("AccountName")
    social_info = namecheck_data.get("SocialInfo", {})
    combined_data["uid"] = (
        social_info.get("accountId") if isinstance(social_info, dict) else None
    ) or uid
    combined_data["AccountLevel"] = account_info.get("AccountLevel")
    combined_data["region"] = account_info.get("AccountRegion")
    combined_data["AccountLastLogin"] = account_info.get("AccountLastLogin")

    bancheck_data = results.get("bancheck") or {}
    combined_data["status"] = bancheck_data.get("status")
    combined_data["is_banned"] = bancheck_data.get("is_banned")
    combined_data["credits"] = bancheck_data.get("credits")

    # No nickname and at least one upstream answered (bancheck answers
    # NOT BANNED even for unregistered UIDs): not registered in Garena.
    # Both upstreams failing is an outage, not proof the UID is missing.
    if not combined_data["nickname"] and (
        results.get("namecheck") is not None
        or results.get("bancheck") is not None
    ):
        combined_data["status"] = "NOT_FOUND"
        combined_data["error"] = (
            f"This {uid} does Not Exist In The Garena database or "
            "Has Not Fully Registered In a Region."
        )
        return combined_data

    if results.get("namecheck") is None and results.get("bancheck") is None:
        combined_data["error"] = "Upstream services are temporarily unavailable."
        return combined_data
    if results.get("bancheck") is None:
        combined_data["error"] = "Bancheck API request failed."

    if combined_data["AccountLastLogin"]:
        try:
            timestamp = int(combined_data["AccountLastLogin"])
            last_login_date = datetime.datetime.fromtimestamp(timestamp)
        except (ValueError, TypeError):
            try:
                date_str = str(combined_data["AccountLastLogin"]).rsplit(' ', 1)[0]
                last_login_date = datetime.datetime.strptime(date_str, '%Y-%m-%d %H:%M:%S')
            except (ValueError, TypeError):
                last_login_date = None

        if last_login_date:
            combined_data["AccountLastLogin"] = last_login_date.strftime('%Y-%m-%d')
            diff = datetime.datetime.now() - last_login_date
            total_seconds = diff.total_seconds()
            if total_seconds < 3600:
                combined_data["Last_Login"] = "Just now" if total_seconds < 60 else f"{int(total_seconds // 60)} Minute{'s' if int(total_seconds // 60) != 1 else ''} Ago"
            elif total_seconds < 86400:
                hours = int(total_seconds // 3600)
                combined_data["Last_Login"] = f"{hours} Hour{'s' if hours != 1 else ''} Ago"
            elif diff.days < 30:
                combined_data["Last_Login"] = f"{diff.days} Day{'s' if diff.days != 1 else ''} Ago"
            elif diff.days < 365:
                months, days = diff.days // 30, diff.days % 30
                combined_data["Last_Login"] = f"{months} Month{'s' if months != 1 else ''} And {days} Day{'s' if days != 1 else ''} Ago"
            else:
                remaining = diff.days % 365
                years, months, days = diff.days // 365, remaining // 30, remaining % 30
                combined_data["Last_Login"] = f"{years} Year{'s' if years != 1 else ''} {months} Month{'s' if months != 1 else ''} And {days} Day{'s' if days != 1 else ''} Ago"

    return combined_data


@app.route('/bancheck', methods=['GET'])
def bancheck():
    uid = request.args.get('uid')
    if not uid:
        return Response(json.dumps({"error": "UID is required"}, indent=2, sort_keys=False), mimetype='application/json'), 400
    
    # Validate UID format (should be numeric)
    if not uid.isdigit():
        return Response(json.dumps({"error": "Invalid UID format. UID must be numeric."}, indent=2, sort_keys=False), mimetype='application/json'), 400
    
    # Get BAN_KEY from environment variables
    ban_key = os.getenv('BAN_KEY', 'none')

    try:
        result = get_combined_data(uid, ban_key)
        
        if result.get("status") == "NOT_FOUND":
            return Response(json.dumps(result, indent=2, sort_keys=False), mimetype='application/json'), 404

        # If there's an error in the result, return 503 (Service Unavailable)
        if result.get("error"):
            return Response(json.dumps(result, indent=2, sort_keys=False), mimetype='application/json'), 503
        
        return Response(json.dumps(result, indent=2, sort_keys=False), mimetype='application/json')
    except Exception as e:
        logger.error(f"HTTP     | /bancheck unexpected error | uid={uid} | {str(e)}")
        error_response = {
            "error": f"Internal server error: {str(e)}",
            "uid": uid
        }
        return Response(json.dumps(error_response, indent=2, sort_keys=False), mimetype='application/json'), 500

if __name__ == '__main__':
    port = int(os.getenv('PORT', '5000'))
    logger.info(f"TSun BanCheck ready | http://127.0.0.1:{port}")

    if serve is not None:
        serve(app, host='0.0.0.0', port=port, threads=int(os.getenv('WEB_CONCURRENCY', '8')))
    else:
        app.run(host='0.0.0.0', port=port, debug=False, use_reloader=False, threaded=True)
