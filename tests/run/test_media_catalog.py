"""Current media grammar and the separate read-only conversion report."""
import unittest
from fruitfly_agent.providers.specs import ModelSpec
from fruitfly_agent.run.configuration.model_catalog import media_conversion_report


class MediaCatalog(unittest.TestCase):
    def test_diff_and_rejections(self):
        prefix = "models:\n  example:\n    capabilities: "
        diff = media_conversion_report(prefix + "{vision: true, audio: true, audio_data_url: true, video: true}")
        for word in ("input_modalities", "image", "data_url", "video_url", "---", "+++"):
            self.assertIn(word, diff)
        for flags in ("audio_data_url: true", "audio: 1", "vision: false, input_modalities: [text]", "extra: false"):
            with self.assertRaises(ValueError):
                media_conversion_report(prefix + "{" + flags + "}")

    def test_spec(self):
        fields = dict(sdk="openai", model="example", protocol="chat-completions", context_window=16000)
        raw = dict(fields, capabilities=dict(input_modalities=["video", "text", "audio"]),
                   media=dict(video=dict(encoding="video_url"), audio=dict(encoding="data_url")))
        spec = ModelSpec.from_dict("fixture", raw)
        self.assertEqual(spec.to_dict()["capabilities"]["input_modalities"], ["text", "audio", "video"])
        self.assertEqual(spec, ModelSpec.from_dict("fixture", spec.to_dict()))
        for change in (dict(media={}), dict(protocol="responses"), dict(media=dict(video=dict(encoding="guess"))),
                       dict(capabilities=dict(vision=True)), dict(capabilities=dict(input_modalities=["text", "text"]))):
            with self.assertRaises(ValueError):
                ModelSpec.from_dict("fixture", raw | change)
