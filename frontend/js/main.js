/**
 * Solar Voice Agent - Main Frontend Logic
 */

document.addEventListener('DOMContentLoaded', () => {
    const callBtn     = document.getElementById('call-btn');
    const statusText  = document.getElementById('status-text');
    const chatContent = document.getElementById('transcript');
    const userInput   = document.getElementById('chat-input');
    const sendBtn     = document.getElementById('send-btn');

    let isCalling          = false;
    let socket             = null;
    let mediaRecorder      = null;
    let stream             = null;
    let vadContext         = null;
    let playbackContext    = null;
    let currentSource      = null;
    let isBrowserSpeaking  = false;

    // Module-level timing gates — shared between VAD and playAudio
    let agentSpeakingUntil = 0;   // VAD ignores speech detection while agent plays
    let bargeInAllowedAt   = 0;   // barge-in blocked until this time (lead-in grace)
    let startupGraceUntil  = 0;   // all mic blocked for first N ms after connect

    if (callBtn)   callBtn.addEventListener('click', toggleCall);
    if (sendBtn)   sendBtn.addEventListener('click', sendTextMessage);
    if (userInput) userInput.addEventListener('keypress', e => { if (e.key === 'Enter') sendTextMessage(); });

    // ── Call Control ─────────────────────────────────────────────────────────

    function toggleCall() {
        if (!isCalling) startCall(); else endCall();
    }

    async function startCall() {
        isCalling = true;
        callBtn.innerText = 'End Call';
        callBtn.classList.add('active');
        statusText.innerText = 'Connecting...';
        if (userInput) userInput.disabled = false;
        if (sendBtn)   sendBtn.disabled   = false;

        // Unlock AudioContext on user gesture — required by browser autoplay policy
        playbackContext = new (window.AudioContext || window.webkitAudioContext)();
        await playbackContext.resume();

        const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
        socket = new WebSocket(`${protocol}//${window.location.host}/ws/call`);

        socket.onopen = () => {
            statusText.innerText = 'Listening...';
            addMessage('system', 'Connected to voice server.');
            startupGraceUntil = Date.now() + 2500; // block mic for 2.5s on connect
            startMicrophone();
        };

        socket.onmessage = (event) => {
            const data = JSON.parse(event.data);
            if      (data.type === 'transcript')      addMessage(data.role, data.text);
            else if (data.type === 'audio')           playAudio(data.data);
            else if (data.type === 'tts_text')        speakWithBrowser(data.data);
            else if (data.type === 'stop_audio')      stopAllAudio();
            else if (data.type === 'order_confirmed') showOrderSuccess(data.details);
        };

        socket.onerror = err => console.error('WebSocket error:', err);
        socket.onclose = () => { if (isCalling) endCall(); };
    }

    function endCall() {
        isCalling = false;
        callBtn.innerText = 'Start Call';
        callBtn.classList.remove('active');
        statusText.innerText = 'Call Ended';
        if (userInput) userInput.disabled = true;
        if (sendBtn)   sendBtn.disabled   = true;

        stopAllAudio();
        if (mediaRecorder && mediaRecorder.state === 'recording') mediaRecorder.stop();
        if (stream)          stream.getTracks().forEach(t => t.stop());
        if (vadContext)      vadContext.close();
        if (playbackContext) playbackContext.close();
        if (socket)          socket.close();

        stream = vadContext = playbackContext = socket = mediaRecorder = null;
        agentSpeakingUntil = bargeInAllowedAt = startupGraceUntil = 0;
    }

    // ── Microphone & VAD ─────────────────────────────────────────────────────

    async function startMicrophone() {
        try {
            stream = await navigator.mediaDevices.getUserMedia({ audio: true });
            setupVAD(stream);
        } catch (err) {
            console.warn('Microphone error:', err);
            addMessage('system', 'No microphone found. You can still type below.');
        }
    }

    function setupVAD(stream) {
        vadContext = new (window.AudioContext || window.webkitAudioContext)();
        const source   = vadContext.createMediaStreamSource(stream);
        const analyser = vadContext.createAnalyser();
        analyser.fftSize = 256;
        source.connect(analyser);
        const dataArray = new Uint8Array(analyser.frequencyBinCount);

        const VOLUME_THRESHOLD    = 40;   // min peak to count as speech
        const BARGE_IN_THRESHOLD  = 80;   // peak to interrupt agent
        const BARGE_IN_FRAMES     = 8;    // must exceed threshold for N consecutive frames
        const SILENCE_BEFORE_SEND = 600;  // halved from 1200ms to stop recording faster
        const RESET_AFTER_SILENCE = 2000; // halved from 4000ms to reset idle buffers faster
        const MIN_SPEECH_MS       = 400;  // reduced from 600ms to capture short turns ("yes", "ok") quickly

        const opts = MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
            ? { mimeType: 'audio/webm;codecs=opus' } : {};
        mediaRecorder = new MediaRecorder(stream, opts);

        let isSpeaking    = false;
        let hasSpoken     = false;
        let hasBargedIn   = false;
        let speechStart   = null;
        let lastSpeech    = null;
        let silenceTimer  = null;
        let resetTimer    = null;
        let audioChunks   = [];
        let bargeInFrames = 0;  // consecutive loud frames counter

        mediaRecorder.ondataavailable = e => { if (e.data.size > 0) audioChunks.push(e.data); };

        mediaRecorder.onstop = () => {
            const duration = (lastSpeech && speechStart) ? lastSpeech - speechStart : 0;
            if (hasSpoken && duration >= MIN_SPEECH_MS && audioChunks.length > 0
                    && socket && socket.readyState === WebSocket.OPEN) {
                socket.send(new Blob(audioChunks, { type: mediaRecorder.mimeType }));
            }
            audioChunks = []; hasSpoken = false; speechStart = null; lastSpeech = null;

            if (isCalling) {
                setTimeout(() => {
                    if (isCalling && mediaRecorder && mediaRecorder.state !== 'recording') {
                        mediaRecorder.start();
                        scheduleReset();
                    }
                }, 10);
            }
        };

        function scheduleReset() {
            if (resetTimer) clearTimeout(resetTimer);
            resetTimer = setTimeout(() => {
                if (!isSpeaking && mediaRecorder && mediaRecorder.state === 'recording')
                    mediaRecorder.stop();
            }, RESET_AFTER_SILENCE);
        }

        mediaRecorder.start();
        scheduleReset();

        function checkVolume() {
            if (!isCalling) return;
            analyser.getByteFrequencyData(dataArray);
            let peak = 0;
            for (let i = 0; i < dataArray.length; i++) if (dataArray[i] > peak) peak = dataArray[i];

            const now             = Date.now();
            const agentSpeaking   = now < agentSpeakingUntil;
            const bargeInAllowed  = now > bargeInAllowedAt;
            const inStartupGrace  = now < startupGraceUntil;

            // ── Barge-in: fires WHILE agent is speaking, after lead-in grace ──
            if (agentSpeaking && bargeInAllowed && peak > BARGE_IN_THRESHOLD) {
                bargeInFrames++;
                if (bargeInFrames >= BARGE_IN_FRAMES && !hasBargedIn) {
                    stopAllAudio();
                    if (socket && socket.readyState === WebSocket.OPEN)
                        socket.send(JSON.stringify({ type: 'barge_in' }));
                    hasBargedIn = true;
                }
            } else {
                bargeInFrames = 0;
            }

            // ── Normal VAD: only when agent is silent and past startup grace ──
            if (!agentSpeaking && !inStartupGrace) {
                if (peak > VOLUME_THRESHOLD) {
                    if (!isSpeaking) {
                        isSpeaking = true; hasBargedIn = false;
                        if (!hasSpoken) { hasSpoken = true; speechStart = now; }
                        if (resetTimer) clearTimeout(resetTimer);
                    }
                    lastSpeech = now;
                    if (silenceTimer) { clearTimeout(silenceTimer); silenceTimer = null; }
                } else {
                    if (isSpeaking) {
                        isSpeaking = false;
                        if (hasSpoken && !silenceTimer) {
                            silenceTimer = setTimeout(() => {
                                silenceTimer = null;
                                if (mediaRecorder && mediaRecorder.state === 'recording')
                                    mediaRecorder.stop();
                            }, SILENCE_BEFORE_SEND);
                        }
                    }
                }
            }

            requestAnimationFrame(checkVolume);
        }
        checkVolume();
    }

    // ── Audio Playback ────────────────────────────────────────────────────────

    async function playAudio(base64Audio) {
        stopAllAudio();
        startupGraceUntil = 0; // clear startup grace once first audio arrives
        statusText.innerText = 'Agent Speaking...';

        try {
            const binary = atob(base64Audio);
            const buf    = new ArrayBuffer(binary.length);
            const view   = new Uint8Array(buf);
            for (let i = 0; i < binary.length; i++) view[i] = binary.charCodeAt(i);

            const audioBuffer = await playbackContext.decodeAudioData(buf);

            const source = playbackContext.createBufferSource();
            source.buffer = audioBuffer;
            source.connect(playbackContext.destination);
            source.start(0);
            currentSource = source;

            // Set timing gates AFTER decode so they're accurate
            agentSpeakingUntil = Date.now() + (audioBuffer.duration * 1000) + 500;
            bargeInAllowedAt   = Date.now() + 700;

            source.onended = () => {
                currentSource      = null;
                agentSpeakingUntil = 0;
                bargeInAllowedAt   = 0;
                statusText.innerText = 'Listening...';
                if (socket && socket.readyState === WebSocket.OPEN)
                    socket.send(JSON.stringify({ type: 'playback_done' }));
            };
        } catch (e) {
            console.error('Audio decode/play error:', e);
            agentSpeakingUntil = 0;
            bargeInAllowedAt   = 0;
            statusText.innerText = 'Listening...';
        }
    }

    function speakWithBrowser(text) {
        stopAllAudio();
        startupGraceUntil = 0;
        if (!window.speechSynthesis) return;

        const speak = () => {
            const utt = new SpeechSynthesisUtterance(text);
            utt.rate = 1.0; utt.pitch = 1.0; utt.volume = 1.0;
            const voices = window.speechSynthesis.getVoices();
            const voice  = voices.find(v => v.lang.startsWith('en') &&
                (v.name.includes('Male') || v.name.includes('Daniel') || v.name.includes('Alex')))
                || voices.find(v => v.lang.startsWith('en')) || null;
            if (voice) utt.voice = voice;

            isBrowserSpeaking  = true;
            agentSpeakingUntil = Date.now() + 30000;
            bargeInAllowedAt   = Date.now() + 700;
            statusText.innerText = 'Agent Speaking...';

            utt.onend = utt.onerror = () => {
                isBrowserSpeaking  = false;
                agentSpeakingUntil = 0;
                bargeInAllowedAt   = 0;
                statusText.innerText = 'Listening...';
                if (socket && socket.readyState === WebSocket.OPEN)
                    socket.send(JSON.stringify({ type: 'playback_done' }));
            };
            window.speechSynthesis.speak(utt);
        };

        if (window.speechSynthesis.getVoices().length > 0) speak();
        else {
            window.speechSynthesis.onvoiceschanged = () => {
                window.speechSynthesis.onvoiceschanged = null;
                speak();
            };
        }
    }

    function stopAllAudio() {
        if (currentSource) { try { currentSource.stop(); } catch(e) {} currentSource = null; }
        if (isBrowserSpeaking || window.speechSynthesis?.speaking) {
            window.speechSynthesis.cancel();
            isBrowserSpeaking = false;
        }
        agentSpeakingUntil = 0;
        bargeInAllowedAt   = 0;
        statusText.innerText = 'Listening...';
    }

    // ── Text Input ────────────────────────────────────────────────────────────

    function sendTextMessage() {
        if (!userInput) return;
        const text = userInput.value.trim();
        if (text && socket && socket.readyState === WebSocket.OPEN) {
            socket.send(JSON.stringify({ type: 'text', data: text }));
            userInput.value = '';
            stopAllAudio();
        }
    }

    // ── UI Helpers ────────────────────────────────────────────────────────────

    function addMessage(role, text) {
        if (!text || !chatContent) return;
        const div = document.createElement('div');
        div.className = `message ${role}`;
        div.innerText = text;
        chatContent.appendChild(div);
        chatContent.scrollTop = chatContent.scrollHeight;
    }

    function showOrderSuccess(details) {
        const popup = document.getElementById('order-popup');
        const orderDetails = document.getElementById('order-details');
        if (popup && orderDetails) {
            orderDetails.innerText = details;
            popup.classList.remove('hidden');
            setTimeout(() => popup.classList.add('hidden'), 5000);
        }
    }
});
