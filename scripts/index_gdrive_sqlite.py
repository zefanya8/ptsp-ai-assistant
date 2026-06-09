import os, io, time, sqlite3, sys
from dotenv import load_dotenv
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload
from pypdf import PdfReader

load_dotenv()

CREDENTIALS_FILE = 'gdrive-credentials.json'
DB_PATH          = './ptsp_docs.db'
CHUNK_SIZE       = 800
CHUNK_OVERLAP    = 100
BATCH_SIZE       = 500

def get_drive_service():
    creds = service_account.Credentials.from_service_account_file(
        CREDENTIALS_FILE,
        scopes=['https://www.googleapis.com/auth/drive.readonly']
    )
    return build('drive', 'v3', credentials=creds)

def list_all_files(service, folder_id=None, max_depth=10, current_depth=0):
    """List semua file dokumen secara iteratif (bukan rekursif)"""
    all_files = []
    folders_to_process = [folder_id]
    processed_folders = set()

    SUPPORTED_MIMES = [
        'application/pdf',
        'application/msword',
        'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        'application/vnd.ms-excel',
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    ]

    while folders_to_process:
        current_folder = folders_to_process.pop(0)

        if current_folder in processed_folders:
            continue
        processed_folders.add(current_folder)

        # Ambil file dokumen di folder ini
        for mime in SUPPORTED_MIMES:
            query = f"mimeType='{mime}' and trashed=false"
            if current_folder:
                query += f" and '{current_folder}' in parents"
            page_token = None
            retry = 0
            while True:
                try:
                    resp = service.files().list(
                        q=query,
                        spaces='drive',
                        fields='nextPageToken, files(id, name, webViewLink, mimeType)',
                        pageToken=page_token,
                        pageSize=100
                    ).execute()
                    all_files.extend(resp.get('files', []))
                    page_token = resp.get('nextPageToken')
                    if not page_token:
                        break
                    retry = 0
                except Exception as e:
                    retry += 1
                    if retry > 3:
                        print(f'  Skip folder setelah 3x error: {e}')
                        break
                    time.sleep(2 * retry)

        # Ambil subfolder
        try:
            query_folder = "mimeType='application/vnd.google-apps.folder' and trashed=false"
            if current_folder:
                query_folder += f" and '{current_folder}' in parents"
            resp = service.files().list(
                q=query_folder,
                fields='files(id, name)',
                pageSize=100
            ).execute()
            for folder in resp.get('files', []):
                if folder['id'] not in processed_folders:
                    folders_to_process.append(folder['id'])
        except Exception as e:
            print(f'  Warning ambil subfolder: {e}')

    return all_files

def download_file(service, file_id):
    request = service.files().get_media(fileId=file_id)
    buf = io.BytesIO()
    downloader = MediaIoBaseDownload(buf, request)
    done = False
    while not done:
        _, done = downloader.next_chunk()
    buf.seek(0)
    return buf

def extract_text(buf, mime_type, fname):
    try:
        if mime_type == 'application/pdf':
            from pypdf import PdfReader
            return '\n'.join(p.extract_text() or '' for p in PdfReader(buf).pages)
        elif mime_type in ('application/msword',
                           'application/vnd.openxmlformats-officedocument.wordprocessingml.document'):
            from docx import Document
            return '\n'.join(p.text for p in Document(buf).paragraphs)
        elif mime_type in ('application/vnd.ms-excel',
                           'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'):
            import openpyxl
            wb = openpyxl.load_workbook(buf, read_only=True)
            texts = []
            for ws in wb.worksheets:
                for row in ws.iter_rows(values_only=True):
                    texts.append(' | '.join(str(c) for c in row if c))
            return '\n'.join(texts)
    except Exception as e:
        print(f'    Warning ekstrak {fname}: {e}')
    return ''

def chunk_text(text, size=CHUNK_SIZE, overlap=CHUNK_OVERLAP):
    if len(text) <= size:
        return [text] if text.strip() else []
    chunks, start = [], 0
    while start < len(text):
        chunk = text[start:start+size]
        if chunk.strip():
            chunks.append(chunk)
        start += size - overlap
    return chunks

def setup_db(conn):
    conn.execute('''
        CREATE VIRTUAL TABLE IF NOT EXISTS docs
        USING fts5(file_id, file_name, file_path, chunk_id, content, tokenize="unicode61")
    ''')
    conn.execute('''
        CREATE TABLE IF NOT EXISTS indexed_files (
            file_id TEXT PRIMARY KEY,
            file_name TEXT,
            indexed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    conn.commit()

def is_indexed(conn, file_id):
    return conn.execute(
        'SELECT 1 FROM indexed_files WHERE file_id=?', (file_id,)
    ).fetchone() is not None

def insert_chunks(conn, file_id, file_name, file_path, chunks):
    conn.executemany(
        'INSERT INTO docs(file_id, file_name, file_path, chunk_id, content) VALUES(?,?,?,?,?)',
        [(file_id, file_name, file_path, str(j), chunk) for j, chunk in enumerate(chunks)]
    )
    conn.execute(
        'INSERT OR REPLACE INTO indexed_files(file_id, file_name) VALUES(?,?)',
        (file_id, file_name)
    )
    conn.commit()

def main():
    batch_num = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    start_idx = (batch_num - 1) * BATCH_SIZE
    end_idx   = batch_num * BATCH_SIZE

    print(f'\n PTSP AI Assistant — Pengindeksan ke SQLite')
    print(f'='*50)
    print(f'Batch {batch_num}: file ke-{start_idx+1} sampai {end_idx}')

    print('\n[1/4] Menyiapkan database SQLite...')
    conn = sqlite3.connect(DB_PATH)
    setup_db(conn)
    total_indexed = conn.execute('SELECT COUNT(*) FROM indexed_files').fetchone()[0]
    print(f'File sudah terindeks: {total_indexed}')

    print('\n[2/4] Menghubungkan ke Google Drive...')
    service = get_drive_service()
    folder_id = os.getenv('GDRIVE_FOLDER_ID')
    print('Mengambil daftar file (mungkin butuh beberapa menit)...')
    all_files = list_all_files(service, folder_id)
    total = len(all_files)
    print(f'Total file ditemukan: {total}')

    files = all_files[start_idx:end_idx]
    print(f'File batch ini: {len(files)}')

    print(f'\n[3/4] Mengekstrak dan mengindeks...')
    total_chunks = 0
    skipped = 0

    for i, f in enumerate(files):
        fname     = f['name']
        fid       = f['id']
        mime      = f.get('mimeType', '')
        global_idx = start_idx + i + 1

        if is_indexed(conn, fid):
            skipped += 1
            continue

        print(f'  [{global_idx}/{total}] {fname}')
        try:
            buf  = download_file(service, fid)
            text = extract_text(buf, mime, fname)
            if not text.strip():
                print(f'    Dilewati: tidak ada teks.')
                conn.execute(
                    'INSERT OR REPLACE INTO indexed_files(file_id, file_name) VALUES(?,?)',
                    (fid, fname)
                )
                conn.commit()
                continue

            chunks = chunk_text(text)
            if not chunks:
                continue

            insert_chunks(conn, fid, fname, f.get('webViewLink',''), chunks)
            total_chunks += len(chunks)
            print(f'    {len(chunks)} chunks')

        except Exception as e:
            print(f'    Error: {e}')
        time.sleep(0.1)

    conn.close()
    db_size = os.path.getsize(DB_PATH) / (1024**3)

    print(f'\n[4/4] Batch {batch_num} selesai!')
    print(f'  File diproses : {len(files) - skipped}')
    print(f'  File diskip   : {skipped}')
    print(f'  Chunks baru   : {total_chunks}')
    print(f'  Ukuran DB     : {db_size:.2f} GB')

    next_batch = batch_num + 1
    if (next_batch - 1) * BATCH_SIZE < total:
        print(f'\nJalankan batch berikutnya:')
        print(f'  nohup venv/bin/python scripts/index_gdrive_sqlite.py {next_batch} > indexing_sqlite.log 2>&1 &')
    else:
        print(f'\nSemua {total} file sudah selesai diindeks!')

if __name__ == '__main__':
    main()
