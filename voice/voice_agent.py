"""
voice/voice_agent.py — Chef AI v5.0
Groq Whisper STT with Indian accent support + Browser TTS.
"""

import io
import os
import base64
import tempfile
from typing import Optional


def transcribe_audio_groq(audio_bytes: bytes, client, filename: str = "audio.webm") -> str:
    """Transcribe audio using Groq Whisper (supports Indian accent)."""
    try:
        with tempfile.NamedTemporaryFile(suffix=f".{filename.split('.')[-1]}", delete=False) as tmp:
            tmp.write(audio_bytes)
            tmp_path = tmp.name

        with open(tmp_path, "rb") as audio_file:
            transcription = client.audio.transcriptions.create(
                file=(filename, audio_file.read()),
                model="whisper-large-v3-turbo",
                response_format="text",
                language="en",
                temperature=0.0,
            )
        os.unlink(tmp_path)
        return transcription.strip() if isinstance(transcription, str) else transcription.text.strip()
    except Exception as e:
        return f"[Transcription error: {e}]"


def transcribe_audio_b64(audio_b64: str, client, fmt: str = "webm") -> str:
    """Transcribe from base64-encoded audio."""
    return transcribe_audio_groq(base64.b64decode(audio_b64), client, f"recording.{fmt}")


def get_tts_js(text: str, rate: float = 0.95, pitch: float = 1.0) -> str:
    """Browser Web Speech API TTS — no API key needed."""
    safe = text.replace("\\", "\\\\").replace("`", "\\`").replace("$", "\\$")
    return f"""
    <script>
    (function() {{
        if (!window.speechSynthesis) return;
        window.speechSynthesis.cancel();
        const rawText = `{safe}`;
        const clean = rawText
            .replace(/#{1,6}\\s/g,'').replace(/\\*{{1,3}}([^*]+)\\*{{1,3}}/g,'$1')
            .replace(/`[^`]+`/g,'').replace(/\\[([^\\]]+)\\]\\([^)]+\\)/g,'$1')
            .replace(/[|\\-]{{2,}}/g,'').replace(/•/g,'').trim();
        const chunks = clean.match(/.{{1,200}}(?:[.!?]|$)/g) || [clean];
        let idx = 0;
        function next() {{
            if (idx >= chunks.length) return;
            const u = new SpeechSynthesisUtterance(chunks[idx]);
            u.rate = {rate}; u.pitch = {pitch}; u.volume = 1.0;
            const voices = window.speechSynthesis.getVoices();
            const v = voices.find(v => v.lang==='en-US' && v.localService)
                   || voices.find(v => v.lang==='en-US') || voices[0];
            if (v) u.voice = v;
            u.onend = () => {{ idx++; next(); }};
            window.speechSynthesis.speak(u);
        }}
        if (window.speechSynthesis.getVoices().length === 0)
            window.speechSynthesis.onvoiceschanged = next;
        else next();
    }})();
    </script>"""


def get_stop_tts_js() -> str:
    return "<script>window.speechSynthesis && window.speechSynthesis.cancel();</script>"


def render_voice_recorder_html() -> str:
    """Self-contained HTML/JS audio recorder with real-time timer."""
    return """
    <style>
    .vc { display:flex;align-items:center;gap:12px;padding:14px 18px;background:#f8fafc;
          border:1px solid #e2e8f0;border-radius:14px;font-family:Inter,sans-serif; }
    #vBtn { width:48px;height:48px;border-radius:50%;border:none;cursor:pointer;font-size:1.3rem;
            background:linear-gradient(135deg,#f97316,#e11d48);color:white;
            display:flex;align-items:center;justify-content:center;transition:all .2s;
            box-shadow:0 2px 12px rgba(249,115,22,.4); }
    #vBtn.rec { background:linear-gradient(135deg,#ef4444,#dc2626);animation:p .8s infinite; }
    @keyframes p { 0%,100%{transform:scale(1)} 50%{transform:scale(1.12)} }
    #vSt { font-size:.82rem;color:#64748b; }
    #vSt.a { color:#ef4444;font-weight:600; }
    #vTm { font-family:monospace;font-size:.75rem;color:#94a3b8; }
    .vu { display:flex;gap:3px;align-items:flex-end;height:28px;margin-left:auto; }
    .vu-bar { width:4px;background:#e2e8f0;border-radius:2px;transition:height .1s; }
    </style>
    <div class="vc">
        <button id="vBtn" onclick="toggleRec()">🎤</button>
        <div>
            <div id="vSt">Click to speak</div>
            <div id="vTm"></div>
        </div>
        <div class="vu" id="vuMeter">
            <div class="vu-bar" id="b1" style="height:8px"></div>
            <div class="vu-bar" id="b2" style="height:14px"></div>
            <div class="vu-bar" id="b3" style="height:20px"></div>
            <div class="vu-bar" id="b4" style="height:14px"></div>
            <div class="vu-bar" id="b5" style="height:8px"></div>
        </div>
    </div>
    <script>
    let mr, chunks=[], ti, sec=0, stream=null, ac=null, analyser=null, rafId=null;
    async function toggleRec() {
        const btn=document.getElementById('vBtn'), st=document.getElementById('vSt'), tm=document.getElementById('vTm');
        if (mr && mr.state==='recording') {
            mr.stop(); clearInterval(ti);
            btn.innerHTML='🎤'; btn.classList.remove('rec');
            st.textContent='Processing...'; st.classList.remove('a');
            stopVU();
        } else {
            try {
                stream = await navigator.mediaDevices.getUserMedia({audio:true});
                startVU(stream);
                chunks=[]; mr=new MediaRecorder(stream,{mimeType:'audio/webm'});
                mr.ondataavailable=e=>chunks.push(e.data);
                mr.onstop=async()=>{
                    const blob=new Blob(chunks,{type:'audio/webm'});
                    const reader=new FileReader();
                    reader.onloadend=()=>{
                        const b64=reader.result.split(',')[1];
                        window.parent.postMessage({type:'streamlit:setComponentValue',value:{audio_b64:b64,format:'webm'}},'*');
                        st.textContent='✅ Sent for transcription!'; tm.textContent='';
                    };
                    reader.readAsDataURL(blob);
                    stream.getTracks().forEach(t=>t.stop());
                };
                mr.start(); sec=0;
                ti=setInterval(()=>{
                    sec++; const m=Math.floor(sec/60), s=String(sec%60).padStart(2,'0');
                    tm.textContent=`${m}:${s}`;
                    if(sec>=90){mr.stop();clearInterval(ti);}
                },1000);
                btn.innerHTML='⏹️'; btn.classList.add('rec');
                st.textContent='● Recording...'; st.classList.add('a');
            } catch(e) { st.textContent='❌ Mic access denied'; }
        }
    }
    function startVU(stream) {
        ac=new AudioContext();
        analyser=ac.createAnalyser(); analyser.fftSize=32;
        ac.createMediaStreamSource(stream).connect(analyser);
        const data=new Uint8Array(analyser.frequencyBinCount);
        const bars=['b1','b2','b3','b4','b5'];
        function draw() {
            analyser.getByteFrequencyData(data);
            bars.forEach((id,i)=>{
                const h=Math.max(4,Math.min(28,(data[i*2]||0)/255*28));
                document.getElementById(id).style.cssText=`height:${h}px;background:#f97316`;
            });
            rafId=requestAnimationFrame(draw);
        }
        draw();
    }
    function stopVU() {
        if(rafId) cancelAnimationFrame(rafId);
        ['b1','b2','b3','b4','b5'].forEach(id=>{
            const el=document.getElementById(id);
            if(el){el.style.height='8px';el.style.background='#e2e8f0';}
        });
    }
    </script>"""


def render_voice_input_ui(client) -> Optional[str]:
    """Streamlit voice input UI with live visualizer."""
    import streamlit as st
    import streamlit.components.v1 as components

    st.markdown("**🎙️ Voice Input** — Powered by Groq Whisper (Indian accent supported)")
    col1, col2 = st.columns([3, 1])
    with col1:
        audio_file = st.file_uploader(
            "Upload audio file", type=["wav", "mp3", "m4a", "ogg", "webm", "flac"],
            key="voice_upload", label_visibility="collapsed"
        )
    with col2:
        if st.button("🎙️ Record", use_container_width=True, key="show_recorder_btn"):
            st.session_state["show_recorder"] = not st.session_state.get("show_recorder", False)

    if st.session_state.get("show_recorder"):
        result = components.html(render_voice_recorder_html(), height=80)
        if result and isinstance(result, dict) and "audio_b64" in result:
            with st.spinner("🔊 Transcribing with Whisper…"):
                text = transcribe_audio_b64(result["audio_b64"], client)
            if not text.startswith("["):
                st.success(f"📝 Heard: *{text}*")
                st.session_state["show_recorder"] = False
                return text
            else:
                st.error(text)

    if audio_file:
        with st.spinner("🔊 Transcribing…"):
            text = transcribe_audio_groq(audio_file.read(), client, audio_file.name)
        if not text.startswith("["):
            st.success(f"📝 Transcribed: *{text}*")
            return text
        else:
            st.error(text)

    return None