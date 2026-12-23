import 'package:flutter/material.dart';

const lendingAvailable = false;

class LendingPanel {
  LendingPanel(VoidCallback onChange);
  List<String> get pages => const [];
  String get selected => '';
  void navigate(String page) {}
  void reset() {}
  Widget build() => const SizedBox.shrink();
}
