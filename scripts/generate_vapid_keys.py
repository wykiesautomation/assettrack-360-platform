#!/usr/bin/env python3
"""Print the two settings that switch on web push. Run once, then store them as environment
variables on BOTH the web service and the worker (Render). Keep the private key secret."""
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location('security_rules', Path(__file__).resolve().parents[1] / 'app' / 'security_rules.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
private, public = module.generate_vapid_keys()
print('VAPID_PRIVATE_KEY=' + private)
print('VAPID_PUBLIC_KEY=' + public)
print('VAPID_SUBJECT=mailto:you@yourdomain.co.za   (use a real contact address)')
