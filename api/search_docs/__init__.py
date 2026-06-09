import os, json, sqlite3, logging
import azure.functions as func
from groq import Groq

groq_client = Groq(api_key=os.environ['GROQ_API_KEY'])
GROQ_MODEL = os.environ.get('GROQ_MODEL', 'llama-3.3-70b-versatile')
DB_PATH = os.environ.get('DB_PATH', './ptsp_docs.db')

def search_documents(query: str, top_k: int = 5):
    try:
        conn = sqlite3.connect(DB_PATH)
        # Bersihkan query untuk FTS5
        clean_query = ' '.join(
            w for w in query.split()
            if len(w) > 1 and w.isalnum()
        )
        if not clean_query:
            clean_query = query
        rows = conn.execute('''
            SELECT file_name, file_path, content,
                   rank * -1 as score
            FROM docs
            WHERE docs MATCH ?
            ORDER BY rank
            LIMIT ?
        ''', (clean_query, top_k)).fetchall()
        conn.close()
        return [
            {'file_name': r[0], 'file_path': r[1],
             'content': r[2], 'score': r[3]}
            for r in rows
        ]
    except Exception as e:
        logging.error(f'Search error: {e}')
        return []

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
Jawab HANYA berdasarkan dokumen yang diberikan.
Sebutkan nama file sumber untuk setiap informasi yang Anda berikan.
Gunakan Bahasa Indonesia yang formal dan jelas.
Jika informasi tidak ada di dokumen, katakan dengan jelas dan sebutkan file yang paling mendekati topik pertanyaan.'''},
            {'role': 'user', 'content': f'Konteks dokumen:\n\n{context}\n\nPertanyaan: {query}'}
        ]

        completion = groq_client.chat.completions.create(
            model=GROQ_MODEL,
            messages=messages,
            max_tokens=1500,
            temperature=0.1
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
