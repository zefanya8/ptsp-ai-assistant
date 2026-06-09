from google.oauth2 import service_account
from googleapiclient.discovery import build
import os
from dotenv import load_dotenv
load_dotenv()

creds = service_account.Credentials.from_service_account_file(
    'gdrive-credentials.json',
    scopes=['https://www.googleapis.com/auth/drive.readonly']
)
service = build('drive', 'v3', credentials=creds)
folder_id = os.getenv('GDRIVE_FOLDER_ID')

mime_types = {
    'PDF': 'application/pdf',
    'DOCX': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'DOC': 'application/msword',
    'XLSX': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    'XLS': 'application/vnd.ms-excel',
}

for name, mime in mime_types.items():
    query = f"mimeType='{mime}' and trashed=false"
    if folder_id:
        query += f" and '{folder_id}' in parents"
    resp = service.files().list(
        q=query, spaces='drive',
        fields='nextPageToken, files(id)',
        pageSize=1000
    ).execute()
    count = len(resp.get('files', []))
    while resp.get('nextPageToken'):
        resp = service.files().list(
            q=query, spaces='drive',
            fields='nextPageToken, files(id)',
            pageSize=1000,
            pageToken=resp['nextPageToken']
        ).execute()
        count += len(resp.get('files', []))
    print(f'{name}: {count} file')
