import importlib
import logging
import sys
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)


class Detector:
    def __init__(self):
        self.modules = {}
        self.errors = {}
        self.lock = Lock()

    def load(self):
        import torch
        torch.set_num_threads(2)
        # The supplied modules use sibling absolute imports. Keep their files intact.
        ai_directory = str(Path(__file__).resolve().parents[1] / 'ai')
        if ai_directory not in sys.path:
            sys.path.insert(0, ai_directory)
        for name, module_name in [('url', 'qr_url_analyzer'), ('message', 'message_analyzer'), ('deepfake', 'deepfake_analyzer')]:
            try:
                self.modules[name] = importlib.import_module(module_name)
                self.errors.pop(name, None)
                logger.info('%s model loaded', name)
            except Exception:
                self.errors[name] = 'MODEL_LOAD_FAILED'
                logger.exception('%s model could not be loaded', name)

    @property
    def ready(self):
        return all(name in self.modules for name in ('url', 'message', 'deepfake'))

    def analyze(self, name, value):
        module_name = 'url' if name == 'qr' else name
        if module_name not in self.modules:
            raise RuntimeError('MODEL_NOT_READY')
        with self.lock:
            module = self.modules[module_name]
            if name == 'url':
                result = module.analyze_url_api(value)
                details = result['data']['details']
                parsed = urlsplit(details['original_url'])
                details.update(normalized_url=details['original_url'], hostname=parsed.hostname, scheme=parsed.scheme)
            elif name == 'qr':
                result = module.analyze_qr_api(value)
                details = result['data']['details']
                details.update(
                    content_type='url' if details['qr_payload_type'] == 'url' else 'text',
                    decoded_text=details['raw_payload'],
                    normalized_url=details.get('original_url'),
                )
            elif name == 'message':
                result = module.analyze_message_api(value)
            else:
                result = module.analyze_deepfake_bytes_api(value)
        return result


detector = Detector()
