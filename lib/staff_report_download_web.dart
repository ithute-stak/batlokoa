// ignore_for_file: deprecated_member_use, avoid_web_libraries_in_flutter
import 'dart:html' as html;

bool get reportDownloadSupported => true;
void saveReport(List<int> bytes, String filename, String mime) {
  final url = html.Url.createObjectUrlFromBlob(html.Blob([bytes], mime));
  final anchor = html.AnchorElement(href: url)..download = filename;
  try {
    html.document.body!.append(anchor);
    anchor.click();
  } finally {
    anchor.remove();
    Future<void>.delayed(const Duration(seconds: 1), () => html.Url.revokeObjectUrl(url));
  }
}
