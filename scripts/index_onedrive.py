import os, json, time
import msal, requests
from pathlib import Path
from dotenv import load_dotenv
from azure.search.documents import SearchClient
from azure.search.documents.indexes import SearchIndexClient
from azure.search.documents.indexes.models import (
    SearchIndex, SimpleField, SearchableField,
    SearchFieldDataType, SemanticConfiguration,
    SemanticSearch, SemanticPrioritizedFields, SemanticField
)
from azure.core.credentials import AzureKeyCredential

load_dotenv()

CLIENT_ID     = os.getenv('AZURE_CLIENT_ID')
TENANT_ID     = os.getenv('AZURE_TENANT_ID')
SEARCH_EP     = os.getenv('AZURE_SEARCH_ENDPOINT')
SEARCH_KEY    = os.getenv('AZURE_SEARCH_KEY')
INDEX_NAME    = os.getenv('AZURE_SEARCH_INDEX', 'ptsp-documents')
FOLDER_PATH   = os.getenv('ONEDRIVE_FOLDER_PATH', '/')
SCOPES = ['https://graph.microsoft.com/Files.Read.All']

def get_token():
    app = msal.PublicClientApplication(
        CLIENT_ID,
        authority=f'https://login.microsoftonline.com/{TENANT_ID}'
    )
    accounts = app.get_accounts()
    if accounts:
        result = app.acquire_token_silent(SCOPES, account=accounts[0])
        if result and 'access_token' in result:
            return result['access_token']
    flow = app.initiate_device_flow(scopes=SCOPES)
    print('\n' + '='*55)
    print('LOGIN MICROSOFT:')
    print(flow['message'])
    print('='*55 + '\n')
    result = app.acquire_token_by_device_flow(flow)
    return result['access_token']

def get_files(token, folder_path='/'):
    headers = {'Authorization': f'Bearer {token}'}
    if folder_path == '/':
        url = 'https://graph.microsoft.com/v1.0/me/drive/root/children'
    else:
        encoded = requests.utils.quote(folder_path)
        url = f'https://graph.microsoft.com/v1.0/me/drive/root:{encoded}:/children'
    files = []
    while url:
        r = requests.get(url, headers=headers)
        data = r.json()
        for item in data.get('value', []):
            if 'folder' in item:
                sub = folder_path.rstrip('/') + '/' + item['name']
                files.extend(get_files(token, sub))
            elif 'file' in item:
                ext = Path(item['name']).suffix.lower()
                if ext in {'.pdf','.docx','.txt','.xlsx','.pptx','.md','.csv'}:
                    files.append(item)
        url = data.get('@odata.nextLink')
    return files

def extract_text(content, ext, fname):
    try:
        if ext in ('.txt','.md','.csv'):
            return content.decode('utf-8', errors='ignore')
        elif ext == '.pdf':
            import io
            from pypdf import PdfReader
            return '\n'.join(p.extract_text() or '' for p in PdfReader(io.BytesIO(content)).pages)
        elif ext == '.docx':
            import io
            from docx import Document
            return '\n'.join(p.text for p in Document(io.BytesIO(content)).paragraphs)
        elif ext == '.xlsx':
            import io, openpyxl
            wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True)
            return '\n'.join(
                ' | '.join(str(c) for c in row if c)
                for ws in wb.worksheets for row in ws.iter_rows(values_only=True)
            )
        elif ext == '.pptx':
            import io
            from pptx import Presentation
            prs = Presentation(io.BytesIO(content))
            return '\n'.join(
                shape.text for slide in prs.slides
                for shape in slide.shapes if hasattr(shape,'text')
            )
    except Exception as e:
        print(f'  Warning: {fname}: {e}')
    return ''

def chunk_text(text, size=800, overlap=100):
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
    print('\n PTSP AI Assistant — Pengindeksan OneDrive')
    print('='*50)
    print('\n[1/4] Menyiapkan index...')
    create_index()
    print('\n[2/4] Login Microsoft 365...')
    token = get_token()
    files = get_files(token, FOLDER_PATH)
    print(f'Ditemukan {len(files)} file.')
    print('\n[3/4] Memproses dokumen...')
    all_docs = []
    for i, item in enumerate(files):
        fname = item['name']
        ext = Path(fname).suffix.lower()
        print(f'  [{i+1}/{len(files)}] {fname}')
        headers = {'Authorization': f'Bearer {token}'}
        r = requests.get(
            f'https://graph.microsoft.com/v1.0/me/drive/items/{item["id"]}',
            headers=headers
        )
        url = r.json().get('@microsoft.graph.downloadUrl')
        if not url:
            continue
        content = requests.get(url).content
        text = extract_text(content, ext, fname)
        if not text.strip():
            continue
        for j, chunk in enumerate(chunk_text(text)):
            all_docs.append({
                'id': f'{item["id"]}_{j}',
                'content': chunk,
                'file_name': fname,
                'file_path': item.get('webUrl', ''),
                'chunk_id': j
            })
        time.sleep(0.2)
    print(f'\n[4/4] Upload {len(all_docs)} chunks ke Azure Search...')
    cred = AzureKeyCredential(SEARCH_KEY)
    sc = SearchClient(endpoint=SEARCH_EP, index_name=INDEX_NAME, credential=cred)
    for i in range(0, len(all_docs), 100):
        sc.upload_documents(documents=all_docs[i:i+100])
        print(f'  Batch {i//100+1} selesai')
    print(f'\nSelesai! {len(files)} file → {len(all_docs)} chunks terindeks.')

if __name__ == '__main__':
    main()
