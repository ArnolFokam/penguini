"""Record from the microphone and turn speech into text, all on this machine."""
import os
import threading

import gi
import numpy

gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402

MODEL = os.environ.get("PENGUINI_WHISPER", "small")
LANGUAGE = os.environ.get("PENGUINI_LANGUAGE")  # e.g. "en"; detected if unset
RATE = 16000


def load_model():
    from faster_whisper import WhisperModel
    return WhisperModel(MODEL, device="cpu", compute_type="int8")


class Voice:
    def __init__(self):
        Gst.init(None)
        self._pipeline = None
        self._audio = bytearray()
        self._model = None
        self._loading = threading.Lock()
        # Load ahead of the first use, without holding up the app.
        threading.Thread(target=self.model, daemon=True).start()

    def model(self):
        with self._loading:
            if self._model is None:
                self._model = load_model()
            return self._model

    def start(self):
        self.stop()
        self._audio = audio = bytearray()
        pipeline = Gst.parse_launch(
            "pulsesrc ! audioconvert ! audioresample ! "
            f"audio/x-raw,format=S16LE,rate={RATE},channels=1 ! "
            "appsink name=sink emit-signals=true sync=false")

        def on_sample(sink):
            buffer = sink.emit("pull-sample").get_buffer()
            audio.extend(buffer.extract_dup(0, buffer.get_size()))
            return Gst.FlowReturn.OK

        pipeline.get_by_name("sink").connect("new-sample", on_sample)
        if pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            pipeline.set_state(Gst.State.NULL)
            raise RuntimeError("cannot open the microphone")
        self._pipeline = pipeline

    @property
    def recording(self):
        return self._pipeline is not None

    def stop(self):
        """Stop recording and return the audio as samples between -1 and 1."""
        if self._pipeline is not None:
            self._pipeline.set_state(Gst.State.NULL)
            self._pipeline = None
        data = bytes(self._audio[:len(self._audio) // 2 * 2])
        self._audio = bytearray()
        return numpy.frombuffer(data, numpy.int16).astype(numpy.float32) / 32768

    def transcribe(self, samples):
        """samples may also be the path of a sound file."""
        # The voice filter stops silence from being "heard" as words.
        segments, _ = self.model().transcribe(
            samples, language=LANGUAGE, vad_filter=True)
        return " ".join(segment.text.strip() for segment in segments)
