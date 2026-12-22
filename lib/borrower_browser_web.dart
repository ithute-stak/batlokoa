import 'dart:js_interop';

@JS('location.assign')
external void _navigate(JSString url);

void signIn() => _navigate('/api/v1/auth/login'.toJS);

@JS('document.createElement')
external _Anchor _anchor(JSString tag);

extension type _Anchor(JSObject _) implements JSObject {
  external set href(JSString url);
  external set download(JSString filename);
  external void click();
}

void saveCopy(String pdf, int version) {
  final link = _anchor('a'.toJS);
  link.href = 'data:application/pdf;base64,$pdf'.toJS;
  link.download = 'Batlokoa-agreement-v$version.pdf'.toJS;
  link.click();
}

void continueActivation(String url) {
  final uri = Uri.parse(url);
  if (uri.scheme != 'https' || uri.userInfo.isNotEmpty || uri.host.isEmpty) {
    throw const FormatException('Invalid sign-in address');
  }
  _navigate(uri.toString().toJS);
}
