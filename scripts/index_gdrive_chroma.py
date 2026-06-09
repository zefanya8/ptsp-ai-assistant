import os, io, time
from dotenv import load_dotenv
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload
from pypdf import PdfReader
import chromadb

load_dotenv()

CREDENTIALS_FILE = 'gdrive-credentials.json'
CHROMA_PATH      = './chroma_db'
COLLECTION_NAME  = 'ptsp-documents'
CHUNK_SIZE       = 800
CHUNK_OVERLAP    = 100
BATCH_SIZE       = 500  # Proses per 500 file

def get_drive_service():
    creds = service_account.Credentials.from_service_account_file(
        CREDENTIALS_FILE,
        scopes=['https://www.googleapis.com/auth/drive.readonly']
    )
    return build('drive', 'v3', credentials=creds)

def list_pdfs_recursive(service, folder_id=None):
    all_files = []
    query = "mimeType='application/pdf' and trashed=false"
    if folder_id:
        query += f" and '{folder_id}' in parents"
    page_token = None
    while True:
        resp = service.files().list(
            q=query,
            spaces='drive',
            fields='nextPageToken, files(id, name, webViewLink)',
            pageToken=page_token,
            pageSize=100
        ).execute()
        all_files.extend(resp.get('files', []))
        page_token = resp.get('nextPageToken')
        if not page_token:
            break
    query2 = "mimeType='application/vnd.google-apps.folder' and trashed=false"
    if folder_id:
        query2 += f" and '{folder_id}' in parents"
    resp2 = service.files().list(
        q=query2, fields='files(id, name)', pageSize=100
    ).execute()
    for folder in resp2.get('files', []):
        all_files.extend(list_pdfs_recursive(service, folder['id']))
    return all_files

def download_pdf(service, file_id):
    request = service.files().get_media(fileId=file_id)
    buf = io.BytesIO()
    downloader = MediaIoBaseDownload(buf, request)
    done = False
    while not done:
        _, done = downloader.next_chunk()
    buf.seek(0)
    return buf

def extract_text(pdf_buf):
    try:
        reader = PdfReader(pdf_buf)
        return '\n'.join(p.extract_text() or '' for p in reader.pages)
    except:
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

def main():
    import sys
    # Ambil argumen batch (default batch 1)
    batch_num = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    start_idx = (batch_num - 1) * BATCH_SIZE
    end_idx   = batch_num * BATCH_SIZE

    print(f'\n PTSP AI Assistant — Pengindeksan Google Drive ke ChromaDB')
    print(f'='*58)
    print(f'Batch {batch_num}: file ke-{start_idx+1} sampai {end_idx}')

    print('\n[1/4] Menyiapkan ChromaDB...')
    client = chromadb.PersistentClient(path=CHROMA_PATH)
    collection = client.get_or_create_collection(
        name=COLLECTION_NAME,
        metadata={"hnsw:space": "cosine"}
    )
    existing = collection.count()
    print(f'Chunks sudah terindeks: {existing}')

    existing_ids = set()
    if existing > 0:
        all_existing = collection.get(include=[])
        existing_ids = set(all_existing['ids'])
    print(f'Akan skip file yang sudah ada.')

    print('\n[2/4] Menghubungkan ke Google Drive...')
    service = get_drive_service()
    folder_id = os.getenv('GDRIVE_FOLDER_ID')
    all_files = list_pdfs_recursive(service, folder_id)
    total = len(all_files)
    print(f'Total file PDF: {total}')

    # Ambil hanya file untuk batch ini
    files = all_files[start_idx:end_idx]
    print(f'File yang akan diproses batch ini: {len(files)}')

    print(f'\n[3/4] Mengekstrak dan mengindeks...')
    total_chunks = 0
    skipped = 0

    for i, f in enumerate(files):
        fname = f['name']
        file_id = f['id']
        global_idx = start_idx + i + 1

        first_chunk_id = f'{file_id}_0'
        if first_chunk_id in existing_ids:
            skipped += 1
            continue

        print(f'  [{global_idx}/{total}] {fname}')
        try:
            buf = download_pdf(service, file_id)
            text = extract_text(buf)
            if not text.strip():
                print(f'    Dilewati: tidak ada teks.')
                continue

            chunks = chunk_text(text)
            if not chunks:
                continue

            ids, docs, metas = [], [], []
            for j, chunk in enumerate(chunks):
                chunk_id = f'{file_id}_{j}'
                if chunk_id not in existing_ids:
                    ids.append(chunk_id)
                    docs.append(chunk)
                    metas.append({
                        'file_name': fname,
                        'file_path': f.get('webViewLink', ''),
                        'chunk_id': j
                    })

            for k in range(0, len(ids), 50):
                collection.add(
                    ids=ids[k:k+50],
                    documents=docs[k:k+50],
                    metadatas=metas[k:k+50]
                )

            total_chunks += len(ids)
            print(f'    {len(ids)} chunks')

        except Exception as e:
            print(f'    Error: {e}')
        time.sleep(0.1)

    print(f'\n[4/4] Batch {batch_num} selesai!')
    print(f'  File diproses : {len(files) - skipped}')
    print(f'  File diskip   : {skipped}')
    print(f'  Chunks baru   : {total_chunks}')
    print(f'  Total di DB   : {collection.count()}')

    # Tampilkan batch berikutnya
    next_batch = batch_num + 1
    next_start = next_batch * BATCH_SIZE - BATCH_SIZE + 1
    if next_start <= total:
        print(f'\nUntuk lanjut ke batch berikutnya jalankan:')
        print(f'  nohup venv/bin/python scripts/index_gdrive_chroma.py {next_batch} > indexing_chroma.log 2>&1 &')
    else:
        print(f'\nSemua {total} file sudah selesai diindeks!')

if __name__ == '__main__':
    main()
