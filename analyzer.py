import re
import csv
import json
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import defaultdict

TOKEN_PATTERN = re.compile(r'<Tkn\d{3}[A-Z]{5}Tkn>')


def _scan_file(file_path, root_path):
    try:
        with open(file_path, 'r', errors='ignore') as f:
            content = f.read()
    except Exception:
        return None

    tokens = TOKEN_PATTERN.findall(content)
    if not tokens:
        return None

    rel_path = os.path.relpath(file_path, root_path)
    token_counts = defaultdict(int)
    for token in tokens:
        token_counts[token] += 1

    return rel_path, dict(token_counts)


def analyze_firmware(directory_path, csv_output_path):
    all_files = [
        os.path.join(dirpath, filename)
        for dirpath, _, filenames in os.walk(directory_path)
        for filename in filenames
    ]

    rows = []                          # (rel_path, token, occurrences)
    global_token_counts = defaultdict(int)

    with ThreadPoolExecutor() as executor:
        futures = {executor.submit(_scan_file, f, directory_path): f for f in all_files}
        for future in as_completed(futures):
            result = future.result()
            if result is None:
                continue
            rel_path, token_counts = result
            for token, count in token_counts.items():
                rows.append((rel_path, token, count))
                global_token_counts[token] += count

    rows.sort(key=lambda x: (x[0], x[2], x[1]))

    with open(csv_output_path, 'w', newline='') as csvfile:
        writer = csv.writer(csvfile)
        writer.writerow(['Path', 'Token', 'Occurrences'])
        for rel_path, token, occurrences in rows:
            writer.writerow([rel_path, token, occurrences])

    totals = dict(global_token_counts)
    print(json.dumps(totals))

    return totals
