/**
 * Solar Voice Agent - Main Frontend Logic
 * - ElevenLabs MP3 audio playback (primary)
 * - Browser Web Speech API fallback (when ElevenLabs quota exceeded)
 * - Fixed silence timeout (2500ms) to prevent mid-sentence splitting
 * - Barge-in support for both audio sources
 */

document.addEventListener('DOMContentLoaded', () => {
    const callBtn = document.getElementById('call-btn');
    const statusText = document.getElementById('status-text');
    const chatContent = document.getElementById('transcript');
    const userInput = document.getElementById('chat-input');
    const sendBtn = document.getElementById('send-btn');

    let isCalling = false;
    let socket = null;
    let mediaRecorder = null;
    let currentAgentAudio = null;   // HTMLAudioElement (ElevenLabs)
    let isBrowserSpeaking = false;  // Web Speech API state
    let audioContext = null;
    let stream = null;

    if (callBtn) callBtn.addEventListener('click', toggleCall);
    if (sendBtn) sendBtn.addEventListener('click', sendTextMessage);
    if (userInput) {
        userInput.addEventListener('keypress', (e) => {
            if (e.key === 'Enter') sendTextMessage();
        });
    }

    // ── Call Control ────────────────────────────────────────────────────────────

    function toggleCall() {
        if (!isCalling) startCall();
        else endCall();
    }

    async function startCall() {
        isCalling = true;
        callBtn.innerText = 'End Call';
        callBtn.classList.add('active');
        statusText.innerText = 'Connecting...';
        if (userInput) userInput.disabled = false;
        if (sendBtn) sendBtn.disabled = false;

        const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
        socket = new WebSocket(`${protocol}//${window.location.host}/ws/call`);

        socket.onopen = () => {
            statusText.innerText = 'Listening...';
            addMessage('system', 'Connected to voice server.');
            startMicrophone();
        };

        socket.onmessage = (event) => {
            const data = JSON.parse(event.data);

            if (data.type === "transcript") {
                addMessage(data.role, data.text);

            } else if (data.type === "audio") {
                // ElevenLabs MP3 audio (paid)
                playElevenLabsAudio(data.data);

            } else if (data.type === "tts_text") {
                // Browser TTS fallback (when ElevenLabs quota exceeded / error)
                speakWithBrowser(data.data);

            } else if (data.type === "stop_audio") {
                stopAllAgentAudio();

            } else if (data.type === "order_confirmed") {
                showOrderSuccess(data.details);
            }
        };

        socket.onerror = (err) => console.error("WebSocket error:", err);
        socket.onclose = () => { if (isCalling) endCall(); };
    }

    function endCall() {
        isCalling = false;
        callBtn.innerText = 'Start Call';
        callBtn.classList.remove('active');
        statusText.innerText = 'Call Ended';
        if (userInput) userInput.disabled = true;
        if (sendBtn) sendBtn.disabled = true;

        if (mediaRecorder && mediaRecorder.state === "recording") mediaRecorder.stop();
        if (socket) socket.close();
        if (audioContext) audioContext.close();
        if (stream) stream.getTracks().forEach(t => t.stop());
        stopAllAgentAudio();
    }

    // ── Microphone & VAD ────────────────────────────────────────────────────────

    async function startMicrophone() {
        try {
            stream = await navigator.mediaDevices.getUserMedia({ audio: true });
            setupVADRecording(stream);
        } catch (err) {
            console.warn("Microphone not available:", err);
            addMessage('system', 'No microphone found. You can still type below.');
        }
    }

    function setupVADRecording(stream) {
        audioContext = new (window.AudioContext || window.webkitAudioContext)();
        const source = audioContext.createMediaStreamSource(stream);
        const analyser = audioContext.createAnalyser();
        analyser.fftSize = 256;
        source.connect(analyser);
        const dataArray = new Uint8Array(analyser.frequencyBinCount);

        const options = MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
            ? { mimeType: 'audio/webm;codecs=opus' } : {};
        mediaRecorder = new MediaRecorder(stream, options);

        // ── Tuning constants ──────────────────────────────────────────────────
        const VOLUME_THRESHOLD = 30;    // Peak frequency amplitude (out of 255) to detect speech
        const BARGE_IN_THRESHOLD = 70;  // Higher peak amplitude required to interrupt agent
        const SILENCE_BEFORE_SEND = 1000; // ms of silence before sending utterance (reduced for speed)
        const RESET_AFTER_SILENCE = 3000; // ms before dropping a fully-silent recording
        const MIN_SPEECH_MS = 400;  // ignore blobs shorter than this (noise/pops)
        // ─────────────────────────────────────────────────────────────────────

        let isSpeaking = false;
        let hasSpoken = false;
        let hasBargedIn = false;
        let speechStartTime = null;
        let lastSpeechTime = null;
        let silenceTimer = null;
        let resetTimer = null;
        let audioChunks = [];

        mediaRecorder.ondataavailable = (e) => {
            if (e.data.size > 0) audioChunks.push(e.data);
        };

        mediaRecorder.onstop = () => {
            const actualSpeechDuration = (lastSpeechTime && speechStartTime) ? (lastSpeechTime - speechStartTime) : 0;

            if (
                hasSpoken &&
                actualSpeechDuration >= MIN_SPEECH_MS &&
                audioChunks.length > 0 &&
                socket &&
                socket.readyState === WebSocket.OPEN
            ) {
                const blob = new Blob(audioChunks, { type: mediaRecorder.mimeType });
                socket.send(blob);
            }

            audioChunks = [];
            hasSpoken = false;
            speechStartTime = null;
            lastSpeechTime = null;

            if (isCalling) {
                // slight delay to avoid InvalidStateError on fast restarts
                setTimeout(() => {
                    if (isCalling && mediaRecorder.state !== "recording") {
                        mediaRecorder.start();
                        startResetTimer();
                    }
                }, 10);
            }
        };

        function startResetTimer() {
            if (resetTimer) clearTimeout(resetTimer);
            resetTimer = setTimeout(() => {
                if (!isSpeaking && mediaRecorder.state === "recording") {
                    mediaRecorder.stop();
                }
            }, RESET_AFTER_SILENCE);
        }

        mediaRecorder.start();
        startResetTimer();

        function checkVolume() {
            if (!isCalling) return;
            analyser.getByteFrequencyData(dataArray);
            
            let peakVolume = 0;
            for (let i = 0; i < dataArray.length; i++) {
                if (dataArray[i] > peakVolume) peakVolume = dataArray[i];
            }

            if (peakVolume > VOLUME_THRESHOLD) {
                // ── User is speaking ──────────────────────────────────────────
                if (!isSpeaking) {
                    isSpeaking = true;
                    hasBargedIn = false;
                    if (!hasSpoken) {
                        hasSpoken = true;
                        speechStartTime = Date.now();
                    }
                    if (resetTimer) clearTimeout(resetTimer);
                }
                lastSpeechTime = Date.now();

                // Barge-in: stop agent audio when user speaks loudly
                if (peakVolume > BARGE_IN_THRESHOLD) {
                    stopAllAgentAudio();
                    if (!hasBargedIn && socket && socket.readyState === WebSocket.OPEN) {
                        socket.send(JSON.stringify({ type: "barge_in" }));
                        hasBargedIn = true;
                    }
                }

                // Cancel pending silence timer — user still talking
                if (silenceTimer) {
                    clearTimeout(silenceTimer);
                    silenceTimer = null;
                }

            } else {
                // ── Silence ───────────────────────────────────────────────────
                if (isSpeaking) {
                    isSpeaking = false;

                    if (hasSpoken && !silenceTimer) {
                        silenceTimer = setTimeout(() => {
                            silenceTimer = null;
                            if (mediaRecorder.state === "recording") {
                                mediaRecorder.stop();
                            }
                        }, SILENCE_BEFORE_SEND);
                    }
                }
            }

            requestAnimationFrame(checkVolume);
        }

        checkVolume();
    }

    // ── Audio Playback ──────────────────────────────────────────────────────────

    /**
     * Play ElevenLabs MP3 audio (base64 encoded).
     */
    function playElevenLabsAudio(base64Audio) {
        stopAllAgentAudio();
        currentAgentAudio = new Audio("data:audio/mpeg;base64," + base64Audio);
        statusText.innerText = 'Agent Speaking...';
        currentAgentAudio.play().catch(e => console.error("Audio play error:", e));
        currentAgentAudio.onended = () => {
            currentAgentAudio = null;
            statusText.innerText = 'Listening...';
        };
    }

    /**
     * Speak text using browser's built-in Web Speech API.
     * Automatic fallback when ElevenLabs quota is exceeded.
     */
    function speakWithBrowser(text) {
        stopAllAgentAudio();

        if (!window.speechSynthesis) {
            console.warn("Browser TTS not supported");
            return;
        }

        // Wait for voices to load if not ready yet
        const speak = () => {
            const utterance = new SpeechSynthesisUtterance(text);
            utterance.rate = 1.0;
            utterance.pitch = 1.0;
            utterance.volume = 1.0;

            // Pick a decent English voice
            const voices = window.speechSynthesis.getVoices();
            const preferred = voices.find(v =>
                v.lang.startsWith('en') &&
                (v.name.includes('Male') || v.name.includes('Daniel') || v.name.includes('Alex'))
            ) || voices.find(v => v.lang.startsWith('en')) || null;
            if (preferred) utterance.voice = preferred;

            isBrowserSpeaking = true;
            statusText.innerText = 'Agent Speaking... (browser TTS)';

            utterance.onend = () => {
                isBrowserSpeaking = false;
                statusText.innerText = 'Listening...';
            };
            utterance.onerror = () => {
                isBrowserSpeaking = false;
                statusText.innerText = 'Listening...';
            };

            window.speechSynthesis.speak(utterance);
        };

        // Voices may not be loaded on first call
        if (window.speechSynthesis.getVoices().length > 0) {
            speak();
        } else {
            window.speechSynthesis.onvoiceschanged = () => {
                window.speechSynthesis.onvoiceschanged = null;
                speak();
            };
        }
    }

    /**
     * Stop ALL agent audio — ElevenLabs HTMLAudio and browser TTS.
     */
    function stopAllAgentAudio() {
        if (currentAgentAudio) {
            currentAgentAudio.pause();
            currentAgentAudio.currentTime = 0;
            currentAgentAudio = null;
        }

        if (isBrowserSpeaking || window.speechSynthesis?.speaking) {
            window.speechSynthesis.cancel();
            isBrowserSpeaking = false;
        }

        statusText.innerText = 'Listening...';
    }

    // ── Text Input ──────────────────────────────────────────────────────────────

    function sendTextMessage() {
        if (!userInput) return;
        const text = userInput.value.trim();
        if (text && socket && socket.readyState === WebSocket.OPEN) {
            socket.send(JSON.stringify({ type: "text", data: text }));
            userInput.value = '';
            stopAllAgentAudio();
        }
    }

    // ── UI Helpers ──────────────────────────────────────────────────────────────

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