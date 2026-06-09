import os, sqlite3, streamlit as st
from groq import Groq
from dotenv import load_dotenv

load_dotenv()

groq_client = Groq(api_key=os.getenv('GROQ_API_KEY'))
GROQ_MODEL  = os.getenv('GROQ_MODEL', 'llama-3.3-70b-versatile')
DB_PATH     = './ptsp_docs.db'

st.set_page_config(page_title='AI Assistant — PTSP', page_icon='🤖', layout='wide')
st.title('🤖 AI Assistant — Unit Evaluasi Proses dan Energi PTSP')
st.caption('Tanyakan apapun tentang dokumen Data Teknis')

KAMUS = {
    'pompa': 'pump', 'pipa': 'pipe', 'katup': 'valve',
    'motor': 'motor', 'listrik': 'electrical', 'pelumas': 'lubrication',
    'oli': 'oil', 'tekanan': 'pressure', 'suhu': 'temperature',
    'aliran': 'flow', 'perawatan': 'maintenance', 'perbaikan': 'repair',
    'instalasi': 'installation', 'prosedur': 'procedure',
    'spesifikasi': 'specification', 'kalibrasi': 'calibration',
    'instrumen': 'instrument', 'kompresor': 'compressor',
    'turbin': 'turbine', 'generator': 'generator', 'kabel': 'cable',
    'keselamatan': 'safety', 'gangguan': 'fault', 'getaran': 'vibration',
    'inspeksi': 'inspection', 'pengujian': 'testing',
    'penggantian': 'replacement', 'pelumasan': 'lubrication',
    'tangki': 'tank', 'pendingin': 'cooling', 'pemanas': 'heating',
    'jarak': 'gap', 'celah': 'gap', 'ukuran': 'dimension',
    'mill': 'mill', 'kiln': 'kiln', 'crusher': 'crusher',
    'separator': 'separator', 'fan': 'fan', 'belt': 'belt',
    'gearbox': 'gearbox', 'hydraulic': 'hydraulic', 'pneumatic': 'pneumatic',
}

def translate_words(query):
    words = query.lower().split()
    return [KAMUS.get(w.strip('.,?!'), w.strip('.,?!')) for w in words]

def search_documents(query, top_k=5):
    try:
        conn = sqlite3.connect(DB_PATH)
        words = translate_words(query)
        results = []
        seen = set()

        def add_results(rows):
            for r in rows:
                key = r[0] + r[2][:50]
                if key not in seen:
                    seen.add(key)
                    results.append({
                        'file_name': r[0],
                        'file_path': r[1],
                        'content': r[2]
                    })

        # Prioritas 1: Frasa 3 kata
        for i in range(len(words)-2):
            phrase = ' '.join(words[i:i+3])
            try:
                rows = conn.execute(
                    'SELECT file_name, file_path, content FROM docs WHERE docs MATCH ? ORDER BY rank LIMIT ?',
                    (f'"{phrase}"', top_k)
                ).fetchall()
                add_results(rows)
            except: pass

        # Prioritas 2: Frasa 2 kata
        for i in range(len(words)-1):
            phrase = ' '.join(words[i:i+2])
            try:
                rows = conn.execute(
                    'SELECT file_name, file_path, content FROM docs WHERE docs MATCH ? ORDER BY rank LIMIT ?',
                    (f'"{phrase}"', top_k)
                ).fetchall()
                add_results(rows)
            except: pass

        # Prioritas 3: Kata tunggal paling spesifik (terpanjang)
        if len(results) < 3:
            sorted_words = sorted(set(words), key=len, reverse=True)
            for word in sorted_words[:3]:
                if len(word) < 3:
                    continue
                try:
                    rows = conn.execute(
                        'SELECT file_name, file_path, content FROM docs WHERE docs MATCH ? ORDER BY rank LIMIT ?',
                        (word, top_k)
                    ).fetchall()
                    add_results(rows)
                except: pass

        conn.close()
        return results[:top_k]

    except Exception as e:
        st.error(f'Search error: {e}')
        return []

@st.cache_resource
def check_db():
    if not os.path.exists(DB_PATH):
        return 0
    conn = sqlite3.connect(DB_PATH)
    count = conn.execute('SELECT COUNT(*) FROM indexed_files').fetchone()[0]
    conn.close()
    return count

total_files = check_db()

with st.sidebar:
    st.header('📊 Status Database')
    st.metric('File Terindeks', f'{total_files:,}')
    st.metric('Model AI', GROQ_MODEL)
    st.divider()
    st.subheader('💡 Contoh Pertanyaan')
    examples = [
        'Raw mill stator gap specification',
        'Pump maintenance procedure',
        'Bearing lubrication interval',
        'Valve calibration procedure',
        'Kiln shell temperature limit',
    ]
    for ex in examples:
        if st.button(ex, use_container_width=True):
            st.session_state['pending_query'] = ex
    st.divider()
    if st.button('🗑️ Hapus riwayat chat', use_container_width=True):
        st.session_state.messages = []
        st.rerun()

if 'messages' not in st.session_state:
    st.session_state.messages = []

for msg in st.session_state.messages:
    with st.chat_message(msg['role']):
        st.markdown(msg['content'])

query = None
if 'pending_query' in st.session_state:
    query = st.session_state.pop('pending_query')
else:
    query = st.chat_input('Ketik pertanyaan (Indonesia atau Inggris)...')

if query:
    st.session_state.messages.append({'role': 'user', 'content': query})
    with st.chat_message('user'):
        st.markdown(query)

    with st.chat_message('assistant'):
        with st.spinner('Mencari di dokumen...'):
            docs = search_documents(query)

            if not docs:
                context = 'Tidak ada dokumen relevan ditemukan.'
            else:
                context = '\n\n---\n\n'.join(
                    f'[{d["file_name"]}]\n{d["content"]}' for d in docs
                )

            messages = [
                {'role': 'system', 'content': '''Anda adalah AI Assistant untuk Unit Evaluasi Proses dan Energi PTSP.
Jawab berdasarkan dokumen yang diberikan.
Sebutkan nama file sumber untuk setiap informasi.
Gunakan Bahasa Indonesia yang formal dan jelas.
Jika dokumen berbahasa Inggris, terjemahkan informasi relevannya ke Bahasa Indonesia.
Jika informasi tidak tersedia, sebutkan file yang paling mendekati topik pertanyaan.'''},
                {'role': 'user', 'content': f'Konteks dokumen:\n\n{context}\n\nPertanyaan: {query}'}
            ]

            try:
                completion = groq_client.chat.completions.create(
                    model=GROQ_MODEL,
                    messages=messages,
                    max_tokens=1500,
                    temperature=0.1
                )
                answer = completion.choices[0].message.content
                st.markdown(answer)

                if docs:
                    st.divider()
                    st.markdown('**📄 Sumber Dokumen:**')
                    for d in docs:
                        if d['file_path']:
                            st.markdown(f"- [{d['file_name']}]({d['file_path']})")
                        else:
                            st.markdown(f"- {d['file_name']}")

                full_answer = answer + '\n\n**Sumber:** ' + ', '.join(
                    d['file_name'] for d in docs
                )
                st.session_state.messages.append(
                    {'role': 'assistant', 'content': full_answer}
                )

            except Exception as e:
                err = f'❌ Error: {e}'
                st.error(err)
                st.session_state.messages.append(
                    {'role': 'assistant', 'content': err}
                )
