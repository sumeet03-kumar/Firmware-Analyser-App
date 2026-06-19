"""
Tests for the Flask HTTP routes defined in app.py:
  POST /analyze          – synchronous analysis
  POST /analyze/async    – async job submission
  GET  /results/<job_id> – job status polling
"""
import time
import pytest
import io
from unittest.mock import patch

from app import _jobs, _jobs_lock
from conftest import make_zip, FIRMWARE_CONTENT_WITH_TOKENS, FIRMWARE_CONTENT_NO_TOKENS


def _upload(client, route, zip_bytes=None, field='file', filename='firmware.zip'):
    """POST a zip to *route* as a multipart form upload."""
    data = {}
    if zip_bytes is not None:
        data[field] = (zip_bytes, filename)
    return client.post(route, data=data, content_type='multipart/form-data')

# POST /analyze  (synchronous)

class TestAnalyzeSync:
    def test_no_file_returns_400(self, client):
        resp = client.post('/analyze', data={}, content_type='multipart/form-data')
        assert resp.status_code == 400
        assert 'error' in resp.get_json()

    def test_invalid_zip_returns_400(self, client):
        resp = _upload(client, '/analyze', io.BytesIO(b'not a zip'))
        assert resp.status_code == 400
        body = resp.get_json()
        assert 'error' in body
        assert 'zip' in body['error'].lower()

    def test_valid_zip_with_tokens_returns_200(self, client):
        zip_bytes = make_zip({'firmware.txt': FIRMWARE_CONTENT_WITH_TOKENS})
        resp = _upload(client, '/analyze', io.BytesIO(zip_bytes))
        assert resp.status_code == 200
        body = resp.get_json()
        assert isinstance(body, dict)
        assert body.get('<Tkn001ABCDETkn>') == 2
        assert body.get('<Tkn002XYZABTkn>') == 1

    def test_valid_zip_no_tokens_returns_empty_dict(self, client):
        zip_bytes = make_zip({'plain.txt': FIRMWARE_CONTENT_NO_TOKENS})
        resp = _upload(client, '/analyze', io.BytesIO(zip_bytes))
        assert resp.status_code == 200
        assert resp.get_json() == {}

    def test_multiple_files_tokens_aggregated(self, client):
        zip_bytes = make_zip({
            'a.txt': '<Tkn001ABCDETkn>',
            'b.txt': '<Tkn001ABCDETkn> <Tkn001ABCDETkn>',
        })
        resp = _upload(client, '/analyze', io.BytesIO(zip_bytes))
        assert resp.status_code == 200
        body = resp.get_json()
        assert body.get('<Tkn001ABCDETkn>') == 3

    def test_wrong_field_name_returns_400(self, client):
        zip_bytes = make_zip({'f.txt': 'x'})
        resp = _upload(client, '/analyze', io.BytesIO(zip_bytes), field='data')
        assert resp.status_code == 400

    def test_analyze_exception_returns_500(self, client):
        """Test that unhandled exceptions in analyze_firmware return 500 with error message."""
        zip_bytes = make_zip({'f.txt': FIRMWARE_CONTENT_WITH_TOKENS})
        with patch('app.analyze_firmware', side_effect=ValueError('Simulated analysis error')):
            resp = _upload(client, '/analyze', io.BytesIO(zip_bytes))
        assert resp.status_code == 500
        body = resp.get_json()
        assert 'error' in body
        assert 'Simulated analysis error' in body['error']


# POST /analyze/async

class TestAnalyzeAsync:
    def test_no_file_returns_400(self, client):
        resp = client.post('/analyze/async', data={}, content_type='multipart/form-data')
        assert resp.status_code == 400
        assert 'error' in resp.get_json()

    def test_valid_zip_returns_202_with_job_id(self, client):
        zip_bytes = make_zip({'f.txt': FIRMWARE_CONTENT_WITH_TOKENS})
        resp = _upload(client, '/analyze/async', io.BytesIO(zip_bytes))
        assert resp.status_code == 202
        body = resp.get_json()
        assert 'job_id' in body
        assert isinstance(body['job_id'], str)
        assert len(body['job_id']) > 0

    def test_each_submission_gets_unique_job_id(self, client):
        zip_bytes = make_zip({'f.txt': 'x'})
        r1 = _upload(client, '/analyze/async', io.BytesIO(zip_bytes))
        r2 = _upload(client, '/analyze/async', io.BytesIO(zip_bytes))
        assert r1.get_json()['job_id'] != r2.get_json()['job_id']

    def test_job_registered_as_pending(self, client):
        zip_bytes = make_zip({'f.txt': FIRMWARE_CONTENT_WITH_TOKENS})
        resp = _upload(client, '/analyze/async', io.BytesIO(zip_bytes))
        job_id = resp.get_json()['job_id']

        # Job should be registered immediately (may already be done if fast)
        with _jobs_lock:
            job = _jobs.get(job_id)
        assert job is not None
        assert job['status'] in ('pending', 'done', 'error')


# GET /results/<job_id>

class TestGetResults:
    def test_unknown_job_id_returns_404(self, client):
        resp = client.get('/results/nonexistent-job-id')
        assert resp.status_code == 404
        assert 'error' in resp.get_json()

    def test_pending_job_returns_pending_status(self, client):
        job_id = 'manual-pending-job'
        with _jobs_lock:
            _jobs[job_id] = {'status': 'pending', 'result': None, 'error': None}

        resp = client.get(f'/results/{job_id}')
        assert resp.status_code == 200
        body = resp.get_json()
        assert body['status'] == 'pending'
        assert body['result'] is None
        assert body['error'] is None

    def test_done_job_returns_result(self, client):
        job_id = 'manual-done-job'
        expected_result = {'<Tkn001ABCDETkn>': 3}
        with _jobs_lock:
            _jobs[job_id] = {'status': 'done', 'result': expected_result, 'error': None}

        resp = client.get(f'/results/{job_id}')
        assert resp.status_code == 200
        body = resp.get_json()
        assert body['status'] == 'done'
        assert body['result'] == expected_result
        assert body['error'] is None

    def test_error_job_returns_error_message(self, client):
        job_id = 'manual-error-job'
        with _jobs_lock:
            _jobs[job_id] = {'status': 'error', 'result': None, 'error': 'Bad zip file'}

        resp = client.get(f'/results/{job_id}')
        assert resp.status_code == 200
        body = resp.get_json()
        assert body['status'] == 'error'
        assert body['error'] == 'Bad zip file'
        assert body['result'] is None

    def test_async_job_eventually_completes(self, client):
        zip_bytes = make_zip({'tokens.txt': FIRMWARE_CONTENT_WITH_TOKENS})
        submit_resp = _upload(client, '/analyze/async', io.BytesIO(zip_bytes))
        assert submit_resp.status_code == 202
        job_id = submit_resp.get_json()['job_id']

        # Poll up to 10 seconds
        deadline = time.time() + 10
        status = 'pending'
        while time.time() < deadline:
            poll_resp = client.get(f'/results/{job_id}')
            assert poll_resp.status_code == 200
            body = poll_resp.get_json()
            status = body['status']
            if status != 'pending':
                break
            time.sleep(0.1)

        assert status == 'done', f"Expected 'done', got '{status}'"
        body = client.get(f'/results/{job_id}').get_json()
        assert body['result'].get('<Tkn001ABCDETkn>') == 2
        assert body['result'].get('<Tkn002XYZABTkn>') == 1
