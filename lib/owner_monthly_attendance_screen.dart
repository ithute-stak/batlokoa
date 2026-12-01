import 'package:flutter/material.dart';
import 'bfs_responsive.dart';
import 'staff_gateway.dart';
import 'staff_report_download.dart';

class OwnerMonthlyAttendanceScreen extends StatefulWidget {
  final OwnerMonthlyAttendanceGateway gateway;
  final OwnerMonthlyPunctualityGateway? punctualityGateway;
  const OwnerMonthlyAttendanceScreen({super.key, required this.gateway, this.punctualityGateway});

  @override
  State<OwnerMonthlyAttendanceScreen> createState() => _OwnerMonthlyAttendanceScreenState();
}

class _OwnerMonthlyAttendanceScreenState extends State<OwnerMonthlyAttendanceScreen>
    with WidgetsBindingObserver {
  static DateTime _currentMonth() {
    final now = DateTime.now().toUtc().add(const Duration(hours: 2));
    return DateTime(now.year, now.month);
  }

  DateTime _month = _currentMonth();
  List<OwnerMonthlyAttendanceRow> _rows = [];
  Map<String, OwnerMonthlyPunctualityRow> _punctuality = {};
  bool _punctualityFailed = false;
  bool _busy = false, _failed = false, _foreground = true;
  int _generation = 0;
  bool _exporting = false;
  String get _monthKey => _month.toIso8601String().substring(0, 10);

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    final state = WidgetsBinding.instance.lifecycleState;
    _foreground = state == null || state == AppLifecycleState.resumed;
    if (_foreground) _load();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (!mounted) return;
    _generation++;
    setState(() {
      _foreground = state == AppLifecycleState.resumed;
      _rows = []; _punctuality = {}; _punctualityFailed = false;
      _busy = false;
      _exporting = false;
      _failed = false;
    });
    if (_foreground && ModalRoute.of(context)?.isCurrent == true) _load();
  }

  @override
  void dispose() {
    _generation++;
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  Future<void> _load() async {
    if (_busy || _exporting || !_foreground) return;
    final generation = ++_generation;
    final month = _monthKey;
    setState(() { _busy = true; _failed = false; _rows = []; _punctuality = {}; _punctualityFailed = false; });
    try {
      final rows = <OwnerMonthlyAttendanceRow>[];
      final seen = <String>{}, cursors = <String>{};
      String? cursor;
      for (var i = 0; i < 100; i++) {
        final page = await widget.gateway.monthlyAttendance(month, after: cursor, limit: 100);
        if (!mounted || generation != _generation) return;
        for (final row in page.rows) {
          if (!seen.add(row.employeeId)) throw StateError('Duplicate employee');
          rows.add(row);
        }
        cursor = page.nextAfter;
        if (cursor == null) break;
        if (!cursors.add(cursor) || i == 99) throw StateError('Incomplete monthly report');
      }
      if (mounted && generation == _generation) setState(() => _rows = rows);
      final gateway = widget.punctualityGateway;
      if (gateway != null) {
        try {
          final punctuality = <String, OwnerMonthlyPunctualityRow>{};
          final cursors = <String>{};
          String? cursor;
          for (var i = 0; i < 100; i++) {
            final page = await gateway.monthlyPunctuality(month, after: cursor, limit: 100);
            if (!mounted || generation != _generation) return;
            for (final row in page.rows) {
              if (punctuality.containsKey(row.employeeId)) throw StateError('Duplicate employee');
              punctuality[row.employeeId] = row;
            }
            cursor = page.nextAfter;
            if (cursor == null) break;
            if (!cursors.add(cursor) || i == 99) throw StateError('Incomplete monthly punctuality');
          }
          if (mounted && generation == _generation) setState(() => _punctuality = punctuality);
        } catch (_) {
          if (mounted && generation == _generation) {
            setState(() { _punctuality = {}; _punctualityFailed = true; });
          }
        }
      }
    } catch (_) {
      if (mounted && generation == _generation) {
        setState(() { _failed = true; _rows = []; _punctuality = {}; _punctualityFailed = false; });
      }
    } finally {
      if (mounted && generation == _generation) setState(() => _busy = false);
    }
  }

  void _changeMonth(int offset) {
    if (_busy || _exporting || !_foreground) return;
    final selected = DateTime(_month.year, _month.month + offset);
    if (selected.isAfter(_currentMonth()) || selected.isBefore(DateTime(2020))) return;
    setState(() => _month = selected);
    _load();
  }

  Future<void> _export(String format) async {
    final gateway = widget.gateway;
    if (gateway is! OwnerMonthlyExportGateway || !reportDownloadSupported ||
        _busy || _exporting || !_foreground || _failed || _punctualityFailed) return;
    final generation = _generation;
    final month = _monthKey;
    setState(() => _exporting = true);
    try {
      final bytes = await (gateway as OwnerMonthlyExportGateway).monthlyExport(month, format);
      if (!mounted || generation != _generation || !_foreground ||
          ModalRoute.of(context)?.isCurrent != true) return;
      final mime = format == 'pdf' ? 'application/pdf'
          : 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';
      saveReport(bytes, 'batlokoa-attendance-${month.substring(0, 7)}.$format', mime);
    } catch (_) {
      if (mounted && generation == _generation && _foreground) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Report download unavailable. Please retry.')));
      }
    } finally {
      if (mounted && generation == _generation) setState(() => _exporting = false);
    }
  }

  String _duration(int seconds) => '${seconds ~/ 3600}h ${(seconds ~/ 60) % 60}m';

  Widget _punctualityDetails(OwnerMonthlyPunctualityRow? row) {
    if (_punctualityFailed) return const Text('Punctuality unavailable.');
    if (row == null) return const Text('No explicit roster entries for this month.');
    final c = row.counts;
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text('Scheduled days: ${c['scheduled_days']}'),
      Text('On-time arrivals: ${c['on_time']}'),
      Text('Late arrivals: ${c['late']}'),
      Text('Total lateness after scheduled start: ${_duration(c['total_late_seconds']!)}'),
      Text('No recorded clock-in: ${c['no_recorded_clock_in']}'),
      Text('Pending clock-in: ${c['pending_clock_in']}'),
      Text('Not started: ${c['not_started']}'),
      Text('Unknown shift: ${c['unknown']}'),
      Text('Non-working days: ${c['not_scheduled']}'),
    ]);
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final total = _rows.fold<int>(0, (sum, row) => sum + row.recordedSeconds);
    final open = _rows.fold<int>(0, (sum, row) => sum + row.openSessions);
    final closed = _rows.fold<int>(0, (sum, row) => sum + row.closedSessions);
    return Scaffold(
      appBar: AppBar(title: const Text('Monthly attendance'), actions: [
        IconButton(tooltip: 'Refresh monthly report', icon: const Icon(Icons.refresh),
          onPressed: _busy || _exporting || !_foreground ? null : _load),
      ]),
      body: SafeArea(child: Center(child: ConstrainedBox(
        constraints: const BoxConstraints(minWidth: double.infinity),
        child: ListView(padding: BfsResponsive.pagePadding(context), children: [
          Text('Monthly attendance overview', style: theme.textTheme.headlineSmall),
          const Text('Lesotho calendar month. Completed session duration only; not payroll hours. Employees without records are not counted as absent.'),
          const SizedBox(height: 12),
          Wrap(alignment: WrapAlignment.center, crossAxisAlignment: WrapCrossAlignment.center,
            spacing: 8, children: [
              IconButton(tooltip: 'Previous month', icon: const Icon(Icons.chevron_left),
                onPressed: _busy || _exporting || !_foreground || !_month.isAfter(DateTime(2020)) ? null : () => _changeMonth(-1)),
              Text(MaterialLocalizations.of(context).formatMonthYear(_month),
                style: theme.textTheme.titleLarge),
              IconButton(tooltip: 'Next month', icon: const Icon(Icons.chevron_right),
                onPressed: _busy || _exporting || !_foreground || !_month.isBefore(_currentMonth()) ? null : () => _changeMonth(1)),
            ]),
          if (reportDownloadSupported && widget.gateway is OwnerMonthlyExportGateway)
            Wrap(spacing: 12, runSpacing: 8, children: [
              OutlinedButton.icon(icon: const Icon(Icons.picture_as_pdf),
                label: const Text('Download PDF'),
                onPressed: _busy || _exporting || !_foreground || _failed || _punctualityFailed
                    ? null : () => _export('pdf')),
              OutlinedButton.icon(icon: const Icon(Icons.table_chart),
                label: const Text('Download Excel'),
                onPressed: _busy || _exporting || !_foreground || _failed || _punctualityFailed
                    ? null : () => _export('xlsx')),
            ]),
          if (_busy || _exporting) const LinearProgressIndicator(),
          if (_failed) const Text('Monthly report unavailable or access denied. Refresh to retry.'),
          if (!_busy && !_failed && _foreground) ...[
            const SizedBox(height: 16),
            LayoutBuilder(builder: (context, constraints) {
              final columns = constraints.maxWidth >= 800 ? 4 : constraints.maxWidth >= 400 ? 2 : 1;
              final width = (constraints.maxWidth - (columns - 1) * 12) / columns;
              Widget metric(String label, String value) => SizedBox(width: width,
                child: Card(margin: EdgeInsets.zero, child: Padding(padding: const EdgeInsets.all(16),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text(label),
                    Text(value, style: theme.textTheme.titleLarge?.copyWith(color: theme.colorScheme.primary)),
                  ]))));
              return Wrap(spacing: 12, runSpacing: 12, children: [
                metric('Employees with records', '${_rows.length}'),
                metric('Recorded duration', _duration(total)),
                metric('Completed sessions', '$closed'),
                metric('Open sessions', '$open'),
              ]);
            }),
            const SizedBox(height: 16),
            if (widget.punctualityGateway != null) ...[
              const Text('Punctuality uses explicit roster dates only. Missing clock-ins do not establish absence.'),
              if (_punctualityFailed)
                const Text('Monthly punctuality unavailable. Refresh to retry.'),
            ],
            if (_rows.isEmpty) const Text('No attendance records for this month.'),
            for (final row in _rows)
              Card(child: Padding(padding: const EdgeInsets.all(16),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(row.employeeName ?? 'Unknown employee (ID: ${row.employeeId})',
                    style: theme.textTheme.titleMedium),
                  Text('Recorded duration: ${_duration(row.recordedSeconds)}'),
                  Text('Completed sessions: ${row.closedSessions}'),
                  Text('Open sessions: ${row.openSessions}'),
                  Text('Branches with records: ${row.branchesWithRecords}'),
                  if (widget.punctualityGateway != null) _punctualityDetails(_punctuality[row.employeeId]),
                ]))),
            for (final row in _punctuality.values.where((p) => !_rows.any((a) => a.employeeId == p.employeeId)))
              Card(child: Padding(padding: const EdgeInsets.all(16),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(row.employeeName ?? 'Unknown employee (ID: ${row.employeeId})',
                    style: theme.textTheme.titleMedium),
                  const Text('No attendance sessions recorded for this month.'),
                  _punctualityDetails(row),
                ]))),
          ],
        ]),
      ))),
    );
  }
}
