import 'dart:js_interop';

import 'package:flutter/material.dart';
import 'package:web/web.dart' as web;

const lendingAvailable = bool.fromEnvironment('STAFF_LENDING_ENABLED');

/// The panel uses the staff cookie directly. Only navigation keys cross the
/// boundary. No tokens, account records or role claims are passed by Flutter.
class LendingPanel {
  LendingPanel(this.onChange);

  final VoidCallback onChange;
  web.HTMLIFrameElement? _frame;
  late final JSFunction _listener = _sync.toJS;
  List<String> pages = const [];
  String selected = '';

  void _sync(web.Event event) {
    final frame = _frame;
    if (frame == null || event.target != frame) return;
    final keys = frame.getAttribute('data-pages') ?? '';
    pages = keys.isEmpty ? const [] : keys.split(',');
    selected = frame.getAttribute('data-selected') ?? '';
    onChange();
  }

  void navigate(String page) {
    if (!pages.contains(page)) return;
    final frame = _frame;
    if (frame == null) return;
    frame.setAttribute('data-destination', page);
    frame.dispatchEvent(web.Event('batlokoa-navigate'));
  }

  void reset() {
    _frame?.removeEventListener('batlokoa-menu', _listener);
    _frame?.removeAttribute('src');
    _frame = null;
    pages = const [];
    selected = '';
  }

  void _attach(Object element) {
    reset();
    final frame = element as web.HTMLIFrameElement;
    _frame = frame;
    frame
      ..title = 'Loan management'
      ..style.border = '0'
      ..style.width = '100%'
      ..style.height = '100%'
      ..addEventListener('batlokoa-menu', _listener)
      ..src = '/api/v1/staff/lending/workspace.html';
  }

  Widget build() {
    if (Uri.base.scheme != 'https') {
      return const Center(child: Text('Loan management requires HTTPS.'));
    }
    return HtmlElementView.fromTagName(
      tagName: 'iframe',
      onElementCreated: _attach,
    );
  }
}
