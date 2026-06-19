# Firmware Analyzer

A Flask-based web application that analyzes firmware files to identify and count specific tokens. The analyzer extracts firmware from ZIP archives, scans files for token patterns, and provides both synchronous and asynchronous analysis endpoints.

## Features

- **Token Detection**: Scans firmware files for tokens matching the pattern `<TknXXXAAAAAATkn>` (where XXX is 3 digits and AAAAA is 5 uppercase letters)
- **Dual Analysis Modes**: 
  - Synchronous analysis for quick results
  - Asynchronous analysis for large firmware files
- **CSV Export**: Generates detailed reports with token occurrences per file
- **Thread-Safe Processing**: Uses thread pools for concurrent file scanning
- **Secure Extraction**: Validates ZIP file contents to prevent path traversal attacks
- **Docker Support**: Includes Docker and Docker Compose configuration for easy deployment

## Installation

### Prerequisites
- Python 3.11+
- pip (Python package manager)
- Docker (optional, for containerized deployment)

### Local Setup

1. Clone the repository:
```bash
git clone <repository-url>
cd Firmware-Analyser_Task
```

2. Create a virtual environment (recommended):
```bash
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
```

3. Install dependencies:
```bash
pip install -r requirements.txt
```

## Running the Application

### Local Development

Start the Flask server:
```bash
python app.py
```

The server will run on `http://localhost:5000`

### Docker

Build and run using Docker Compose:
```bash
docker-compose up
```

The application will be accessible at `http://localhost:5000`

## API Endpoints

### 1. Synchronous Analysis

**Endpoint**: `POST /analyze`

Upload a firmware ZIP file and receive token analysis results immediately.

**Request**:
```bash
curl -X POST -F "file=@firmware.zip" http://localhost:5000/analyze
```

**Response** (200 OK):
```json
{
  "<Tkn001ABCDE Tkn>": 42,
  "<Tkn002FGHIJ Tkn>": 15,
  "<Tkn003KLMNO Tkn>": 27
}
```

**Error Responses**:
- `400 Bad Request`: No file provided or invalid ZIP file
- `500 Internal Server Error`: Processing error

### 2. Asynchronous Analysis

**Endpoint**: `POST /analyze/async`

Upload a firmware ZIP file for background analysis and receive a job ID for polling.

**Request**:
```bash
curl -X POST -F "file=@firmware.zip" http://localhost:5000/analyze/async
```

**Response** (202 Accepted):
```json
{
  "job_id": "550e8400-e29b-41d4-a716-446655440000"
}
```

### 3. Get Analysis Results

**Endpoint**: `GET /results/<job_id>`

Retrieve results of an asynchronous analysis job.

**Request**:
```bash
curl http://localhost:5000/results/550e8400-e29b-41d4-a716-446655440000
```

**Response** (200 OK):
```json
{
  "status": "done",
  "result": {
    "<Tkn001ABCDE Tkn>": 42,
    "<Tkn002FGHIJ Tkn>": 15
  },
  "error": null
}
```

**Job Status Values**:
- `pending`: Job is queued or being processed
- `done`: Analysis completed successfully
- `error`: An error occurred during analysis

**Error Response**:
- `404 Not Found`: Job ID does not exist

## Output

Analysis results are provided in two formats:

1. **JSON Response**: Token counts returned directly from API endpoints
2. **CSV File**: Detailed report saved as `<zip_path>_output.csv` containing:
   - `Path`: Relative file path within the firmware
   - `Token`: Token identifier
   - `Occurrences`: Number of times the token appears in that file

## Testing

Run the test suite:
```bash
pytest tests/ -v
```

Run tests with coverage report:
```bash
pytest tests/ --cov=. --cov-report=html --cov-branch
```

Coverage report will be generated in the `htmlcov/` directory.

## Project Structure

```
.
├── app.py              # Flask application and API endpoints
├── analyzer.py         # Token scanning and analysis logic
├── requirements.txt    # Python dependencies
├── Dockerfile          # Docker configuration
├── docker-compose.yml  # Docker Compose configuration
├── tests/              # Test suite
│   ├── conftest.py
│   ├── test_app.py
│   └── test_routes.py
```

## Performance Considerations

- **Max Workers**: The application uses 4 concurrent workers for async analysis. Adjust in `app.py` if needed
- **Large Firmware**: For firmware larger than available memory, use the async endpoint
- **Temporary Files**: Uploaded files and extracted content are cleaned up automatically

## Error Handling

- Invalid ZIP files are rejected with descriptive error messages
- Unsafe zip paths (path traversal attacks) are detected and prevented
- File read errors are gracefully handled with error reporting
- Job IDs for non-existent jobs return 404 responses
