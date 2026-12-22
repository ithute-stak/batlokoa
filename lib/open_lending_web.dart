import 'dart:js_interop';

@JS('window.open')
external JSObject? _open(JSString url, JSString target, JSString features);
const lendingAvailable = bool.fromEnvironment('STAFF_LENDING_ENABLED');
void openLending() {
  if (lendingAvailable && Uri.base.scheme == 'https') {
    _open('/api/v1/staff/lending/index.html'.toJS, '_blank'.toJS, 'noopener,noreferrer'.toJS);
  }
}
