bool get reportDownloadSupported => false;
void saveReport(List<int> bytes, String filename, String mime) {
  throw UnsupportedError('Report downloads require the browser workspace');
}
