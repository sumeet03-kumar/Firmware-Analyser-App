import os
import uuid
import zipfile
import tempfile
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor

from flask import Flask, request, jsonify
from analyzer import analyze_firmware

app = Flask(__name__)

_job_pool = ThreadPoolExecutor(max_workers=4)
_jobs = {}          # job_id -> {'status': str, 'result': dict | None, 'error': str | None}
_jobs_lock = threading.Lock()


def _safe_extract(zf: zipfile.ZipFile, dest: str):
    real_dest = os.path.realpath(dest)
    for member in zf.infolist():
        member_dest = os.path.realpath(os.path.join(dest, member.filename))
        if not member_dest.startswith(real_dest + os.sep) and member_dest != real_dest:
            raise ValueError(f"Unsafe path detected in zip: {member.filename}")
    zf.extractall(dest)


def _extract_and_analyze(zip_path: str) -> dict:
    """Extract firmware zip to a temp dir, run analysis, return token totals."""
    extract_dir = zip_path + "_extracted"
    csv_path = zip_path + "_output.csv"
    os.makedirs(extract_dir, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf:
        _safe_extract(zf, extract_dir)
    return analyze_firmware(extract_dir, csv_path)

def _run(job_id, tmp):
    try:
        stats = _extract_and_analyze(os.path.join(tmp, 'firmware.zip'))
        with _jobs_lock:
            _jobs[job_id]['status'] = 'done'
            _jobs[job_id]['result'] = stats
    except Exception as exc:
        with _jobs_lock:
            _jobs[job_id]['status'] = 'error'
            _jobs[job_id]['error'] = str(exc)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@app.route('/analyze', methods=['POST'])
def analyze():
    """Upload a firmware zip and get token statistics immediately."""
    if 'file' not in request.files:
        return jsonify({'error': 'No file provided. Send a zip as multipart field "file".'}), 400

    tmpdir = tempfile.mkdtemp()
    try:
        zip_path = os.path.join(tmpdir, 'firmware.zip')
        request.files['file'].save(zip_path)
        stats = _extract_and_analyze(zip_path)
        return jsonify(stats)
    except zipfile.BadZipFile:
        return jsonify({'error': 'Uploaded file is not a valid zip archive.'}), 400
    except Exception as e:
        return jsonify({'error': str(e)}), 500
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


@app.route('/analyze/async', methods=['POST'])
def analyze_async():
    if 'file' not in request.files:
        return jsonify({'error': 'No file provided. Send a zip as multipart field "file".'}), 400

    job_id = str(uuid.uuid4())
    tmpdir = tempfile.mkdtemp()
    zip_path = os.path.join(tmpdir, 'firmware.zip')
    request.files['file'].save(zip_path)

    with _jobs_lock:
        _jobs[job_id] = {'status': 'pending', 'result': None, 'error': None}

    _job_pool.submit(_run, job_id, tmpdir)
    return jsonify({'job_id': job_id}), 202


@app.route('/results/<job_id>', methods=['GET'])
def get_results(job_id):
    with _jobs_lock:
        job = _jobs.get(job_id)
    if job is None:
        return jsonify({'error': 'Job not found.'}), 404
    return jsonify(job)


# ---------------------------------------------------------------------------

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=False)
