import 'package:flutter/material.dart';
import 'bfs_responsive.dart';
import 'staff_gateway.dart';
import 'owner_monthly_attendance_screen.dart';

class OwnerAttendanceReportScreen extends StatefulWidget {
  final OwnerAttendanceReportGateway gateway;
  final OwnerPunctualityGateway? punctualityGateway;
  final OwnerMonthlyAttendanceGateway? monthlyGateway;
  const OwnerAttendanceReportScreen({super.key, required this.gateway, this.punctualityGateway, this.monthlyGateway});

  @override
  State<OwnerAttendanceReportScreen> createState() => _OwnerAttendanceReportScreenState();
}

class _OwnerAttendanceReportScreenState extends State<OwnerAttendanceReportScreen>
    with WidgetsBindingObserver {
  static DateTime _today() {
    final now = DateTime.now().toUtc().add(const Duration(hours: 2));
    return DateTime(now.year, now.month, now.day);
  }
  DateTime _day = _today();
  List<OwnerDailyAttendanceBranch> _rows = [];
  List<OwnerPunctualityRow> _punctuality = [];
  bool _punctualityFailed = false;
  bool _busy = false, _failed = false, _foreground = true;
  int _generation = 0;
  String get _date => _day.toIso8601String().substring(0, 10);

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
      _rows = []; _punctuality = []; _punctualityFailed = false;
      _busy = false;
      _failed = false;
    });
    if (_foreground) _load();
  }

  @override
  void dispose() {
    _generation++;
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  Future<void> _load() async {
    if (_busy || !_foreground) return;
    final generation = ++_generation;
    setState(() { _busy = true; _failed = false; _rows = []; _punctuality = []; _punctualityFailed = false; });
    try {
      final rows = await widget.gateway.dailyAttendanceSummary(_date);
      if (!mounted || generation != _generation) return;
      setState(() => _rows = rows);
      final gateway = widget.punctualityGateway;
      if (gateway != null) {
        try {
          final employees = <OwnerPunctualityRow>[];
          final seen = <String>{};
          String? cursor;
          for (var i = 0; i < 100; i++) {
            final page = await gateway.punctuality(_date, after: cursor, limit: 100);
            if (!mounted || generation != _generation) return;
            for (final row in page.rows) {
              if (!seen.add(row.employeeId)) throw StateError('Duplicate employee');
              employees.add(row);
            }
            cursor = page.nextAfter;
            if (cursor == null) break;
            if (i == 99) throw StateError('Incomplete punctuality report');
          }
          if (mounted && generation == _generation) setState(() => _punctuality = employees);
        } catch (_) {
          if (mounted && generation == _generation) {
            setState(() { _punctuality = []; _punctualityFailed = true; });
          }
        }
      }
    } catch (_) {
      if (mounted && generation == _generation) {
        setState(() { _failed = true; _rows = []; _punctuality = []; _punctualityFailed = false; });
      }
    } finally {
      if (mounted && generation == _generation) setState(() => _busy = false);
    }
  }

  Future<void> _pickDate() async {
    final generation = _generation;
    final selected = await showDatePicker(context: context, initialDate: _day,
        firstDate: DateTime(2020), lastDate: _today());
    if (!mounted || selected == null || !_foreground || generation != _generation) return;
    setState(() => _day = selected);
    await _load();
  }

  String _duration(int seconds) => '${seconds ~/ 3600}h ${(seconds ~/ 60) % 60}m';

  String _localTime(DateTime? time) {
    if (time == null) return 'Not recorded';
    final local = time.toUtc().add(const Duration(hours: 2)).toIso8601String();
    return '${local.substring(0, 10)} ${local.substring(11, 16)}';
  }

  String _status(OwnerPunctualityRow row) {
    switch (row.status) {
      case 'on_time': return 'On time';
      case 'late': return 'Late (${row.secondsAfterStart! ~/ 60} min ${row.secondsAfterStart! % 60}s after start)';
      case 'not_started': return 'Not started';
      case 'pending_clock_in': return 'Pending clock-in';
      case 'no_recorded_clock_in': return 'No recorded clock-in';
      case 'not_scheduled': return 'Not scheduled';
      default: return 'Unknown';
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final seconds = _rows.fold<int>(0, (sum, row) => sum + row.recordedSeconds);
    return Scaffold(
      appBar: AppBar(title: const Text('Attendance reports'), actions: [
        IconButton(tooltip: 'Refresh report', onPressed: _busy || !_foreground ? null : _load,
            icon: const Icon(Icons.refresh)),
      ]),
      body: SafeArea(child: Center(child: ConstrainedBox(
        constraints: const BoxConstraints(minWidth: double.infinity),
        child: ListView(padding: BfsResponsive.pagePadding(context), children: [
          Text('Daily attendance overview', style: theme.textTheme.headlineSmall),
          const Text('Lesotho calendar day. Completed session duration only; not payroll hours.'),
          const SizedBox(height: 16),
          if (widget.monthlyGateway != null)
            OutlinedButton.icon(
              icon: const Icon(Icons.date_range),
              label: const Text('Monthly attendance report'),
              onPressed: _busy || !_foreground ? null : () => Navigator.of(context).push(
                MaterialPageRoute<void>(builder: (_) => OwnerMonthlyAttendanceScreen(
                  gateway: widget.monthlyGateway!,
                  punctualityGateway: widget.punctualityGateway != null &&
                      widget.monthlyGateway is OwnerMonthlyPunctualityGateway
                      ? widget.monthlyGateway as OwnerMonthlyPunctualityGateway : null))),
            ),
          OutlinedButton.icon(onPressed: _busy || !_foreground ? null : _pickDate,
              icon: const Icon(Icons.calendar_today), label: Text(_date)),
          if (_busy) const LinearProgressIndicator(),
          if (_failed) const Text('Attendance report unavailable or access denied. Refresh to retry.'),
          if (!_busy && !_failed && _foreground) ...[
            const SizedBox(height: 16),
            Text('Total recorded duration: ${_duration(seconds)}',
                style: theme.textTheme.titleLarge?.copyWith(color: theme.colorScheme.primary)),
            const SizedBox(height: 12),
            if (_rows.isEmpty) const Text('No attendance records for this date.'),
            for (final row in _rows)
              Card(child: Padding(padding: const EdgeInsets.all(16),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(row.branchName ?? 'Unknown branch (ID: ${row.branchId})',
                      style: theme.textTheme.titleMedium),
                  const SizedBox(height: 8),
                  Text('Employees with records: ${row.employeesWithRecords}'),
                  Text('Open sessions: ${row.openSessions}'),
                  Text('Completed sessions: ${row.closedSessions}'),
                  Text('Recorded duration: ${_duration(row.recordedSeconds)}'),
                ]))),
            if (widget.punctualityGateway != null) ...[
              const SizedBox(height: 24),
              Text('Employee punctuality', style: theme.textTheme.titleLarge),
              const Text('Configured roster entries only. Missing clock-in does not prove absence.'),
              if (_punctualityFailed)
                const Text('Punctuality report unavailable. Refresh to retry.')
              else if (_punctuality.isEmpty)
                const Text('No roster entries for this date.')
              else ...[
                Wrap(spacing: 12, runSpacing: 8, children: [
                  for (final status in const ['on_time', 'late', 'no_recorded_clock_in', 'pending_clock_in', 'not_started', 'not_scheduled', 'unknown'])
                    Chip(label: Text('${status.replaceAll('_', ' ')}: ${_punctuality.where((r) => r.status == status).length}')),
                ]),
                for (final row in _punctuality)
                  Card(child: Padding(padding: const EdgeInsets.all(16),
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Text(row.employeeName ?? 'Unknown employee (ID: ${row.employeeId})',
                          style: theme.textTheme.titleMedium),
                      Text(_status(row), style: theme.textTheme.titleSmall?.copyWith(
                          color: row.status == 'late' ? theme.colorScheme.error : null)),
                      Text('Scheduled start: ${_localTime(row.startsAt)}'),
                      Text('Scheduled end: ${_localTime(row.endsAt)}'),
                      Text('Actual clock-in: ${_localTime(row.firstClockIn)}'),
                      if (row.graceMinutes != null) Text('Grace period: ${row.graceMinutes} min'),
                    ]))),
              ],
            ],
          ],
        ]),
      ))),
    );
  }
}
