import os, io, time
from pathlib import Path
from dotenv import load_dotenv
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload
from azure.search.documents import SearchClient
from azure.search.documents.indexes import SearchIndexClient
from azure.search.documents.indexes.models import (
    SearchIndex, SimpleField, SearchableField,
    SearchFieldDataType, SemanticConfiguration,
    SemanticSearch, SemanticPrioritizedFields, SemanticField
)
from azure.core.credentials import AzureKeyCredential
from pypdf import PdfReader

load_dotenv()

CREDENTIALS_FILE = 'gdrive-credentials.json'
SEARCH_EP   = os.getenv('AZURE_SEARCH_ENDPOINT')
SEARCH_KEY  = os.getenv('AZURE_SEARCH_KEY')
INDEX_NAME  = os.getenv('AZURE_SEARCH_INDEX', 'ptsp-documents')
CHUNK_SIZE  = 800
CHUNK_OVERLAP = 100

def get_drive_service():
    creds = service_account.Credentials.from_service_account_file(
        CREDENTIALS_FILE,
        scopes=['https://www.googleapis.com/auth/drive.readonly']
    )
    return build('drive', 'v3', credentials=creds)

def list_pdfs(service, folder_id=None):
    files = []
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
        files.extend(resp.get('files', []))
        page_token = resp.get('nextPageToken')
        if not page_token:
            break
    return files

def list_pdfs_recursive(service, folder_id=None):
    """Ambil semua PDF termasuk subfolder"""
    all_files = []
    # Ambil PDF di folder ini
    all_files.extend(list_pdfs(service, folder_id))
    # Ambil subfolder
    query = "mimeType='application/vnd.google-apps.folder' and trashed=false"
    if folder_id:
        query += f" and '{folder_id}' in parents"
    resp = service.files().list(
        q=query,
        fields='files(id, name)',
        pageSize=100
    ).execute()
    for folder in resp.get('files', []):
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
    except Exception as e:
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

def create_index():
    cred = AzureKeyCredential(SEARCH_KEY)
    client = SearchIndexClient(endpoint=SEARCH_EP, credential=cred)
    fields = [
        SimpleField(name='id', type=SearchFieldDataType.String, key=True),
        SearchableField(name='content', type=SearchFieldDataType.String),
        SimpleField(name='file_name', type=SearchFieldDataType.String, filterable=True),
        SimpleField(name='file_path', type=SearchFieldDataType.String),
        SimpleField(name='chunk_id', type=SearchFieldDataType.Int32),
    ]
    index = SearchIndex(name=INDEX_NAME, fields=fields)
    client.create_or_update_index(index)
    print(f'Index [{INDEX_NAME}] siap.')

def main():
    print('\n PTSP AI Assistant — Pengindeksan Google Drive')
    print('='*52)

    print('\n[1/4] Menyiapkan index Azure Search...')
    create_index()

    print('\n[2/4] Menghubungkan ke Google Drive...')
    service = get_drive_service()

    # Cek apakah ada GDRIVE_FOLDER_ID di .env
    folder_id = os.getenv('GDRIVE_FOLDER_ID')
    if folder_id:
        print(f'Membaca folder ID: {folder_id}')
    else:
        print('Membaca seluruh Google Drive (semua PDF yang di-share ke service account)')

    files = list_pdfs_recursive(service, folder_id)
    print(f'Ditemukan {len(files)} file PDF.')

    if not files:
        print('\nTidak ada file ditemukan!')
        print('Pastikan folder/file sudah di-share ke:')
        creds = service_account.Credentials.from_service_account_file(CREDENTIALS_FILE)
        print(f'  {creds.service_account_email}')
        return

    print('\n[3/4] Mengekstrak teks dari PDF...')
    all_docs = []
    for i, f in enumerate(files):
        fname = f['name']
        print(f'  [{i+1}/{len(files)}] {fname}')
        try:
            buf = download_pdf(service, f['id'])
            text = extract_text(buf)
            if not text.strip():
                print(f'    Dilewati: tidak ada teks.')
                continue
            chunks = chunk_text(text)
            for j, chunk in enumerate(chunks):
                all_docs.append({
                    'id': f'{f["id"]}_{j}',
                    'content': chunk,
                    'file_name': fname,
                    'file_path': f.get('webViewLink', ''),
                    'chunk_id': j
                })
            print(f'    {len(chunks)} chunks')
        except Exception as e:
            print(f'    Error: {e}')
        time.sleep(0.3)

    print(f'\n[4/4] Upload {len(all_docs)} chunks ke Azure Search...')
    cred = AzureKeyCredential(SEARCH_KEY)
    sc = SearchClient(endpoint=SEARCH_EP, index_name=INDEX_NAME, credential=cred)
    for i in range(0, len(all_docs), 100):
        sc.upload_documents(documents=all_docs[i:i+100])
        print(f'  Batch {i//100+1} selesai')

    print(f'\nSelesai! {len(files)} PDF → {len(all_docs)} chunks terindeks.')

if __name__ == '__main__':
    main()
