import os, json, logging
import azure.functions as func
from azure.search.documents import SearchClient
from azure.core.credentials import AzureKeyCredential
from groq import Groq

search_client = SearchClient(
    endpoint=os.environ['AZURE_SEARCH_ENDPOINT'],
    index_name=os.environ.get('AZURE_SEARCH_INDEX', 'ptsp-documents'),
    credential=AzureKeyCredential(os.environ['AZURE_SEARCH_KEY'])
)
groq_client = Groq(api_key=os.environ['GROQ_API_KEY'])
GROQ_MODEL = os.environ.get('GROQ_MODEL', 'llama-3.3-70b-versatile')

def search_documents(query, top_k=5):
    results = search_client.search(
        search_text=query,
        top=top_k,
        select=['id', 'content', 'file_name', 'file_path']
    )
    docs = []
    for r in results:
        docs.append({
            'content': r['content'],
            'file_name': r.get('file_name', 'Unknown'),
            'file_path': r.get('file_path', '')
        })
    return docs

def main(req: func.HttpRequest) -> func.HttpResponse:
    try:
        body = req.get_json()
        query = body.get('query', '').strip()
        if not query:
            return func.HttpResponse(
                json.dumps({'error': 'Query tidak boleh kosong'}),
                status_code=400, mimetype='application/json'
            )
        docs = search_documents(query)
        if not docs:
            context = 'Tidak ada dokumen relevan yang ditemukan.'
        else:
            context = '\n\n---\n\n'.join(
                f'[{d["file_name"]}]\n{d["content"]}' for d in docs
            )
        messages = [
            {'role': 'system', 'content': '''Anda adalah AI Assistant untuk Unit Evaluasi Proses dan Energi PTSP.
Jawab berdasarkan dokumen yang diberikan saja.
Sebutkan nama file sumber untuk setiap informasi.
Gunakan Bahasa Indonesia yang formal.
Jika informasi tidak ada di dokumen, katakan dengan jelas.'''},
            {'role': 'user', 'content': f'Konteks dokumen:\n\n{context}\n\nPertanyaan: {query}'}
        ]
        completion = groq_client.chat.completions.create(
            model=GROQ_MODEL, messages=messages,
            max_tokens=1500, temperature=0.1
        )
        answer = completion.choices[0].message.content
        sources = [{'name': d['file_name'], 'path': d['file_path']} for d in docs]
        return func.HttpResponse(
            json.dumps({'answer': answer, 'sources': sources}, ensure_ascii=False),
            status_code=200, mimetype='application/json'
        )
    except Exception as e:
        logging.error(f'Error: {e}')
        return func.HttpResponse(
            json.dumps({'error': str(e)}),
            status_code=500, mimetype='application/json'
        )
