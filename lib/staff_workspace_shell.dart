import 'open_lending.dart';
import 'package:flutter/material.dart';
import 'batlokoa_design.dart';
import 'batlokoa_logo.dart';
import 'bfs_widgets.dart';
import 'bfs_responsive.dart';
import 'staff_gateway.dart';
import 'staff_client_directory_screen.dart';
import 'staff_client_registration_screen.dart';
import 'owner_staff_management_screen.dart';
import 'staff_attendance_screen.dart';
import 'staff_monitoring_scheduler.dart';
import 'owner_attendance_alerts_screen.dart';
import 'owner_access_events_screen.dart';
import 'owner_work_roster_screen.dart';
import 'owner_attendance_report_screen.dart';
import 'staff_notification_screen.dart';

/// Real LoanHub workspace with deliberate, individual destinations.
class StaffWorkspaceShell extends StatefulWidget {
  final StaffSession session;
  final StaffGateway gateway;
  final Future<void> Function() onLogout;
  final bool busy;
  final String? error;
  const StaffWorkspaceShell({super.key, required this.session,
    required this.gateway, required this.onLogout,
    required this.busy, this.error});
  @override
  State<StaffWorkspaceShell> createState() => _StaffWorkspaceShellState();
}

class _StaffWorkspaceShellState extends State<StaffWorkspaceShell> with WidgetsBindingObserver {
  int tab = 0;
  static const _lendingTab = 4;
  late final LendingPanel _lending = LendingPanel(() {
    if (mounted && tab == _lendingTab) setState(() {});
  });

  void selectTab(int index) {
    if (widget.busy) return;
    if (index == tab) {
      if (tab == _lendingTab) _lending.refresh();
      return;
    }
    if (lendingAvailable) _lending.remember(index == _lendingTab);
    if (tab == _lendingTab) _lending.reset();
    setState(() => tab = index);
  }

  void openLending() => selectTab(_lendingTab);

  static const _sections = <String, (String, IconData)>{
    'dashboard': ('Company dashboard', Icons.dashboard_outlined),
    'loans': ('Loan portfolio', Icons.account_balance_wallet_outlined),
    'overdue': ('Arrears', Icons.schedule_outlined),
    'clients': ('Loan clients', Icons.people_outline),
    'applications': ('Applications', Icons.assignment_outlined),
    'cases': ('Credit committee', Icons.groups_outlined),
    'products': ('Loan products', Icons.inventory_2_outlined),
    'contracts': ('Contracts', Icons.description_outlined),
    'reports': ('Reports', Icons.analytics_outlined),
    'admin-branches': ('Branches', Icons.store_outlined),
    'admin-staff': ('Staff directory', Icons.badge_outlined),
    'admin-roles': ('Roles and permissions', Icons.admin_panel_settings_outlined),
  };

  Widget workspaceNavigation(bool wide, List<NavigationDestination> items) {
    final pages = _lending.pages.where(_sections.containsKey);
    if (!wide) {
      if (tab != _lendingTab || pages.isEmpty) return const SizedBox.shrink();
      return Padding(
        padding: const EdgeInsets.symmetric(horizontal: 16),
        child: DropdownButton<String>(
          isExpanded: true,
          value: pages.contains(_lending.selected) ? _lending.selected : null,
          hint: const Text('Loan management'),
          items: [
            for (final page in pages)
              DropdownMenuItem(value: page, child: Text(_sections[page]!.$1)),
          ],
          onChanged: (page) {
            if (page != null) _lending.navigate(page);
          },
        ),
      );
    }
    return SizedBox(
      width: 232,
      child: Material(
        color: Colors.white,
        child: ListView(
          padding: const EdgeInsets.symmetric(vertical: 12, horizontal: 6),
          children: [
            for (final i in [0, 1, 2, 3, _lendingTab])
              ListTile(
                leading: items[i].icon,
                title: Text(items[i].label),
                selected: tab == i,
                selectedColor: BatlokoaDesign.primaryDark,
                selectedTileColor: const Color(0xFFFFEFF0),
                onTap: () => selectTab(i),
              ),
            if (tab == _lendingTab)
              for (final page in pages)
                ListTile(
                  dense: true,
                  leading: Icon(_sections[page]!.$2, size: 19),
                  title: Text(_sections[page]!.$1),
                  selected: page == _lending.selected,
                  selectedColor: BatlokoaDesign.primaryDark,
                  selectedTileColor: const Color(0xFFFFF4F5),
                  onTap: () => _lending.navigate(page),
                ),
          ],
        ),
      ),
    );
  }

  // Separately released only after the monitoring API and employee notice
  // have been approved. A gateway implementation alone is not activation.
  static const _monitorReleased = bool.fromEnvironment('STAFF_MONITORING_ENABLED');
  StaffMonitoringScheduler? _monitor;
  StaffMonitorReceipt? _lastReading;
  bool _foreground = true;

  @override
  void initState() {
    super.initState();
    if (lendingAvailable && _lending.restore) tab = _lendingTab;
    final lifecycle = WidgetsBinding.instance.lifecycleState;
    _foreground = lifecycle == null || lifecycle == AppLifecycleState.resumed;
    WidgetsBinding.instance.addObserver(this);
    _configureMonitor();
  }

  void _configureMonitor() {
    final gateway = widget.gateway;
    if (_monitorReleased && gateway is StaffAttendanceGateway &&
        gateway is StaffMonitoringGateway) {
      _monitor = StaffMonitoringScheduler(
        attendance: gateway as StaffAttendanceGateway,
        monitoring: gateway as StaffMonitoringGateway,
        onReading: (reading) {
          if (mounted) setState(() => _lastReading = reading);
        },
      );
    }
  }

  @override
  void didUpdateWidget(covariant StaffWorkspaceShell oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!identical(oldWidget.gateway, widget.gateway) ||
        !identical(oldWidget.session, widget.session)) {
      _lending.reset();
      if (lendingAvailable) _lending.remember(false);
      tab = 0;
      _monitor?.stop();
      _monitor = null;
      _lastReading = null;
      _configureMonitor();
    }
    if (widget.busy) {
      _monitor?.stop();
      _lastReading = null;
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (!mounted) return;
    setState(() {
      _foreground = state == AppLifecycleState.resumed;
      if (!_foreground) {
        _monitor?.stop();
        _lastReading = null;
      }
    });
  }

  Future<void> _signOut() async {
    setState(() {
      _monitor?.stop();
      _lastReading = null;
    });
    selectTab(0);
    await widget.onLogout();
  }

  @override
  void dispose() {
    _lending.reset();
    _monitor?.stop();
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  Widget monitoringPanel() {
    final monitor = _monitor!;
    final reading = _lastReading;
    final status = !monitor.enabled ? 'Monitoring paused'
        : reading == null ? 'Location not currently verified'
        : reading.reading == StaffPerimeterReading.unverified
            ? 'Location uncertain'
        : reading.reading == StaffPerimeterReading.inside
            ? 'Location reported inside'
        : 'Location reported outside';
    return Card(child: Column(children: [
      SwitchListTile(
        key: const Key('staff-monitoring-switch'),
        title: const Text('Working-session location monitoring'),
        subtitle: const Text('When enabled, the app checks your office perimeter '
            'every 30 seconds during active attendance. Confirmed transitions '
            'may be reported to management. Monitoring pauses when the app '
            'loses foreground access.'),
        value: monitor.enabled,
        onChanged: !_foreground || widget.busy ? null : (enabled) {
          setState(() {
            _lastReading = null;
            if (enabled) {
              monitor.start();
            } else {
              monitor.stop();
            }
          });
        },
      ),
      Padding(padding: const EdgeInsets.all(12),
        child: Semantics(liveRegion: true, child: Text(status))),
    ]));
  }
  bool get owner => widget.session.role == 'COMPANY_OWNER'
      && widget.session.companyWide;
  bool get canManage => owner && widget.gateway is OwnerStaffManagementGateway;
  static const _ownerAlertsReleased = bool.fromEnvironment('OWNER_ATTENDANCE_ALERTS_ENABLED');
  bool get canViewAttendanceAlerts => _ownerAlertsReleased && owner &&
      widget.gateway is OwnerAttendanceInboxGateway;

  static const _ownerAccessReleased = bool.fromEnvironment('OWNER_ACCESS_INBOX_ENABLED');
  bool get canViewAccessEvents => _ownerAccessReleased && owner &&
      widget.gateway is OwnerAccessInboxGateway;

  static const _ownerRosterReleased = bool.fromEnvironment('OWNER_WORK_ROSTER_ENABLED');
  bool get canManageWorkRoster => _ownerRosterReleased && owner &&
      widget.gateway is OwnerWorkRosterGateway &&
      widget.gateway is OwnerRosterEmployeeGateway;

  static const _notificationInboxReleased =
      bool.fromEnvironment('STAFF_ATTENDANCE_INBOX_ENABLED');
  bool get canViewNotifications => _notificationInboxReleased &&
      widget.gateway is StaffNotificationGateway;

  static const _ownerReportsReleased = bool.fromEnvironment('OWNER_ATTENDANCE_REPORTS_ENABLED');
  bool get canViewAttendanceReports => _ownerReportsReleased && owner &&
      widget.gateway is OwnerAttendanceReportGateway;

  void openAttendanceReports() {
    if (!canViewAttendanceReports || widget.busy || !_foreground) return;
    open(OwnerAttendanceReportScreen(
      gateway: widget.gateway as OwnerAttendanceReportGateway,
      monthlyGateway: widget.gateway is OwnerMonthlyAttendanceGateway
          ? widget.gateway as OwnerMonthlyAttendanceGateway : null,
      punctualityGateway: const bool.fromEnvironment('OWNER_WORK_SHIFTS_ENABLED') &&
          widget.gateway is OwnerPunctualityGateway
          ? widget.gateway as OwnerPunctualityGateway : null,
    ));
  }

  bool get canOpenAttendanceCenter => owner &&
      (canViewAttendanceReports || canViewNotifications || canManageWorkRoster ||
       canViewAccessEvents || canViewAttendanceAlerts || canAttend);

  void openAttendanceCenter() {
    if (!canOpenAttendanceCenter || widget.busy || !_foreground) return;
    open(Scaffold(
      appBar: AppBar(title: const Text('Attendance management')),
      body: SafeArea(child: Center(child: ConstrainedBox(
        constraints: const BoxConstraints(minWidth: double.infinity),
        child: ListView(padding: BfsResponsive.pagePadding(context), children: [
          const BfsSectionTitle(title: 'Attendance management',
            eyebrow: 'COMPANY OWNER',
            subtitle: 'Working schedules, access events and attendance notifications.'),
          const SizedBox(height: 16),
          const Text('Location reports are device readings, not proof of physical '
            'presence. Signing out does not clock an employee out.'),
          const SizedBox(height: 16),
          if (canViewNotifications)
            BfsActionPanel(icon: Icons.notifications_outlined,
              title: 'Notification inbox', description: 'Review your attendance notifications',
              onPressed: openNotifications),
          if (canViewAttendanceAlerts) ...[
            const SizedBox(height: 12),
            BfsActionPanel(icon: Icons.notifications_active_outlined,
              title: 'Perimeter alerts', description: 'Review reported exits and returns',
              onPressed: openAttendanceAlerts),
          ],
          if (canViewAccessEvents) ...[
            const SizedBox(height: 12),
            BfsActionPanel(icon: Icons.login,
              title: 'Access history', description: 'Review outside-office logins and sign-outs',
              onPressed: openAccessEvents),
          ],
          if (canViewAttendanceReports) ...[
            const SizedBox(height: 12),
            KeyedSubtree(key: const Key('owner-open-attendance-reports'),
              child: BfsActionPanel(icon: Icons.bar_chart,
                title: 'Attendance reports', description: 'Review daily recorded attendance by branch',
                onPressed: openAttendanceReports)),
          ],
          if (canManageWorkRoster) ...[
            const SizedBox(height: 12),
            BfsActionPanel(icon: Icons.calendar_month_outlined,
              title: 'Working schedules', description: 'Manage scheduled workdays',
              onPressed: openWorkRoster),
          ],
          if (canAttend) ...[
            const SizedBox(height: 12),
            BfsActionPanel(icon: Icons.access_time_rounded,
              title: 'My attendance', description: 'Manage your own clock-in and clock-out',
              onPressed: openAttendance),
          ],
        ]),
      ))),
    ));
  }

  void openNotifications() {
    if (!canViewNotifications || widget.busy || !_foreground) return;
    open(StaffNotificationScreen(
      gateway: widget.gateway as StaffNotificationGateway,
    ));
  }

  void openWorkRoster() {
    if (!canManageWorkRoster || widget.busy || !_foreground) return;
    open(OwnerWorkRosterScreen(
      roster: widget.gateway as OwnerWorkRosterGateway,
      directory: widget.gateway as OwnerRosterEmployeeGateway,
      shifts: const bool.fromEnvironment('OWNER_WORK_SHIFTS_ENABLED') &&
          widget.gateway is OwnerWorkShiftGateway
          ? widget.gateway as OwnerWorkShiftGateway : null,
    ));
  }

  void openAccessEvents() {
    if (!canViewAccessEvents || widget.busy) return;
    open(OwnerAccessEventsScreen(
      gateway: widget.gateway as OwnerAccessInboxGateway,
    ));
  }

  void openAttendanceAlerts() {
    if (!canViewAttendanceAlerts || widget.busy) return;
    open(OwnerAttendanceAlertsScreen(
      gateway: widget.gateway as OwnerAttendanceInboxGateway,
    ));
  }
  void open(Widget screen) => Navigator.of(context).push(
    MaterialPageRoute<void>(builder: (_) => screen));

  bool _openingAttendance = false;
  bool get canAttend => widget.gateway is StaffAttendanceGateway &&
      widget.gateway is StaffRegistrationBranchGateway;

  Future<void> openAttendance() async {
    if (!canAttend || _openingAttendance || widget.busy) return;
    setState(() => _openingAttendance = true);
    try {
      final rows = await (widget.gateway as StaffRegistrationBranchGateway)
          .registrationBranches();
      if (!mounted) return;
      final branches = <String, String>{
        for (final row in rows) row['id']!: row['name']!,
      };
      await Navigator.of(context).push<void>(MaterialPageRoute<void>(
        builder: (_) => StaffAttendanceScreen(
          staff: widget.session,
          gateway: widget.gateway as StaffAttendanceGateway,
          branches: branches,
        ),
      ));
    } catch (_) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
          content: Text('Attendance branch directory unavailable. Please retry.'),
        ));
      }
    } finally {
      if (mounted) setState(() => _openingAttendance = false);
    }
  }

  void openClients() => open(StaffClientDirectoryScreen(
    gateway: widget.gateway, staff: widget.session));
  void openReview() => open(StaffClientRegistrationScreen(
    staff: widget.session, gateway: widget.gateway));
  void openTeam() {
    if (!canManage) return;
    open(OwnerStaffManagementScreen(
      staff: widget.session,
      gateway: widget.gateway as OwnerStaffManagementGateway));
  }

  Widget page(Widget header, List<Widget> body) => ListView(
    padding: MediaQuery.sizeOf(context).width >= 900
        ? const EdgeInsets.fromLTRB(16, 16, 16, 20)
        : BfsResponsive.pagePadding(context),
    children: [header, const SizedBox(height: 16), ...body],
  );

  Widget actionGrid(List<Widget> items) => LayoutBuilder(
    builder: (context, constraints) {
      final scale = MediaQuery.textScalerOf(context).scale(1).clamp(1.0, 2.5);
      final available = constraints.maxWidth;
      // Keep actions readable on phones and use the available desktop width.
      // Large text retains a single-column layout with natural card height.
      final columns = scale > 1.35 || available < 440
          ? 1 : available < 720 ? 2 : available < 1200 ? 3 : 4;
      if (columns == 1) {
        return Column(children: [
          for (final item in items)
            Padding(padding: const EdgeInsets.only(bottom: 12),
              child: SizedBox(width: double.infinity, child: item)),
        ]);
      }
      return GridView.count(
        crossAxisCount: columns,
        crossAxisSpacing: 12, mainAxisSpacing: 12,
        mainAxisExtent: (available >= 900 ? 132 : 187) * scale,
        shrinkWrap: true,
        physics: const NeverScrollableScrollPhysics(),
        children: items,
      );
    },
  );

  Widget home() => page(
    const BfsSectionTitle(title: 'Welcome back',
      eyebrow: 'YOUR WORKSPACE', subtitle: BatlokoaDesign.motto), [
    Container(
      padding: const EdgeInsets.all(23),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(24),
        gradient: const LinearGradient(
          colors: [BatlokoaDesign.primaryDark, BatlokoaDesign.primary],
          begin: Alignment.topLeft, end: Alignment.bottomRight)),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        const Row(children: [
          Flexible(child: Align(alignment: Alignment.centerLeft,
            child: BfsPill(label: 'CONNECTED TO LOANHUB',
              color: Colors.white, background: Color(0xFF8D1018)))),
          SizedBox(width: 8),
          Icon(Icons.shield_outlined, color: Colors.white70),
        ]),
        const SizedBox(height: 27),
        Text(owner ? 'Company owner workspace' : 'Employee workspace',
          style: const TextStyle(color: Colors.white,
            fontSize: 24, height: 1.2, fontWeight: FontWeight.w800)),
        const SizedBox(height: 9),
        Text(owner ? 'Your business, your people, one secure view.'
          : 'Everything you need for your assigned branch.',
          style: const TextStyle(color: Color(0xFFFFEEEE),
            fontSize: 13, height: 1.6)),
        const SizedBox(height: 22),
        Container(width: double.infinity,
          padding: const EdgeInsets.symmetric(vertical: 12, horizontal: 13),
          decoration: BoxDecoration(color: const Color(0xFF98121A),
            borderRadius: BorderRadius.circular(13)),
          child: Row(children: [
            const Icon(Icons.verified_user_outlined, size: 18,
              color: Color(0xFFFFD7D9)),
            const SizedBox(width: 9),
            Expanded(child: Text(owner ? 'Company-wide staff scope'
                : 'Verified LoanHub access',
              style: const TextStyle(color: Colors.white,
                fontSize: 12, fontWeight: FontWeight.w700))),
          ])),
      ]),
    ),
    if (_monitor != null) ...[
      const SizedBox(height: 16),
      monitoringPanel(),
    ],
    const SizedBox(height: 27),
    Row(children: [
      const Expanded(child: Text('Quick actions', style: TextStyle(
        color: BatlokoaDesign.navy, fontSize: 19,
        fontWeight: FontWeight.w800))),
      TextButton(onPressed: () => setState(() => tab = 1),
        child: const Text('View clients')),
    ]),
    const SizedBox(height: 12),
    actionGrid([
      if (lendingAvailable) BfsActionPanel(icon: Icons.account_balance_rounded,
        title: 'Loan management', description: 'Applications, portfolio and collections',
        primary: true, onPressed: openLending),
      if (canOpenAttendanceCenter)
        KeyedSubtree(key: const Key('owner-open-attendance-center'),
          child: BfsActionPanel(icon: Icons.dashboard_outlined,
            title: 'Attendance management',
            description: 'Schedules, alerts and attendance tools in one place',
            onPressed: openAttendanceCenter)),
      if (canViewNotifications)
        KeyedSubtree(key: const Key('staff-open-notifications'),
          child: BfsActionPanel(icon: Icons.notifications_outlined,
            title: 'Attendance notifications',
            description: owner ? 'Review attendance and access alerts'
                : 'View your clock-in reminders',
            onPressed: openNotifications)),
      if (canManageWorkRoster)
        KeyedSubtree(key: const Key('owner-open-work-roster'),
          child: BfsActionPanel(icon: Icons.calendar_month_outlined,
            title: 'Working schedules', description: 'Assign employee working and non-working days',
            onPressed: openWorkRoster)),
      if (canViewAccessEvents)
        KeyedSubtree(key: const Key('owner-open-access-events'),
          child: BfsActionPanel(icon: Icons.login,
            title: 'Employee access events', description: 'Review outside-office logins and sign-outs',
            onPressed: openAccessEvents)),
      if (canViewAttendanceAlerts)
        KeyedSubtree(key: const Key('owner-open-attendance-alerts'),
          child: BfsActionPanel(icon: Icons.notifications_active_outlined,
            title: 'Attendance alerts', description: 'Review reported office perimeter events',
            onPressed: openAttendanceAlerts)),
      if (canAttend)
        KeyedSubtree(key: const Key('staff-open-attendance'),
          child: BfsActionPanel(icon: Icons.access_time_rounded,
            title: 'My attendance', description: 'Clock in, clock out and view history',
            onPressed: openAttendance)),
      KeyedSubtree(key: const Key('staff-find-clients'),
        child: BfsActionPanel(icon: Icons.manage_search_rounded,
          title: 'Find clients', description: 'Search LoanHub records',
          primary: true, onPressed: openClients)),
      if (canManage)
        KeyedSubtree(key: const Key('owner-manage-employees'),
          child: BfsActionPanel(icon: Icons.groups_2_outlined,
            title: 'Manage team', description: 'People and branches',
            onPressed: openTeam)),
      KeyedSubtree(key: const Key('staff-register-client'),
        child: BfsActionPanel(icon: Icons.person_add_alt_1_outlined,
          title: 'Register client', description: 'Prepare identity review',
          onPressed: openReview)),
    ]),
    const SizedBox(height: 25),
    if (!lendingAvailable)
    const BfsPanel(child: Row(children: [
      Icon(Icons.info_outline, size: 20, color: BatlokoaDesign.accent),
      SizedBox(width: 12),
      Expanded(child: Text('This is a controlled read-only pilot. '
        'Client submission and financial transactions remain disabled.',
        style: TextStyle(fontSize: 12, height: 1.6,
          color: BatlokoaDesign.secondaryInk))),
    ])),
    if (widget.error != null)
      Padding(padding: const EdgeInsets.only(top: 14),
        child: Text(widget.error!,
          style: const TextStyle(color: BatlokoaDesign.primary))),
  ]);

  Widget clients() => page(
    const BfsSectionTitle(eyebrow: 'CUSTOMER SERVICES',
      title: 'Clients', subtitle: 'Find records and prepare identity reviews.'), [
    BfsActionPanel(icon: Icons.manage_search_rounded,
      title: 'Client directory',
      description: 'Search clients by name or account reference',
      primary: true, onPressed: openClients),
    const SizedBox(height: 14),
    BfsActionPanel(icon: Icons.person_add_alt_outlined,
      title: 'New client review',
      description: 'Prepare a client registration for identity checks',
      onPressed: openReview),
    const SizedBox(height: 14),
    if (lendingAvailable)
      BfsActionPanel(icon: Icons.account_balance_rounded, title: 'Loan management',
        description: 'Applications, portfolio and collections', onPressed: openLending)
    else
    const BfsActionPanel(icon: Icons.description_outlined,
      title: 'Loan applications',
      description: 'Application submission is not yet enabled',
      disabled: true),
  ]);

  Widget team() => page(
    const BfsSectionTitle(eyebrow: 'PEOPLE & OPERATIONS',
      title: 'Your team', subtitle: 'A dedicated space for employees.'), [
    if (canManage) ...[
      BfsActionPanel(icon: Icons.groups_outlined,
        title: 'Employee directory',
        description: 'View employees, verification and branches',
        primary: true, onPressed: openTeam),
      const SizedBox(height: 14),
      const BfsPanel(child: Text('Employee registration is a separate screen '
        'and remains subject to authorized LoanHub approval.',
        style: TextStyle(fontSize: 12, height: 1.5,
          color: BatlokoaDesign.silver))),
    ] else
      const BfsPanel(child: Row(children: [
        Icon(Icons.lock_outline, color: BatlokoaDesign.primary),
        SizedBox(width: 12),
        Expanded(child: Text('Staff management is available only to '
          'the company owner.')),
      ])),
  ]);

  Widget account() => page(
    const BfsSectionTitle(eyebrow: 'SECURITY & PREFERENCES',
      title: 'Account', subtitle: 'Your secure LoanHub session.'), [
    BfsPanel(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      const Row(children: [
        Icon(Icons.verified_user_rounded, color: BatlokoaDesign.accent),
        SizedBox(width: 10),
        Expanded(child: Text('Verified LoanHub access',
          softWrap: true, style: TextStyle(fontSize: 16,
            fontWeight: FontWeight.w800, color: BatlokoaDesign.navy))),
      ]),
      const SizedBox(height: 17),
      Text('Role', style: Theme.of(context).textTheme.labelMedium),
      Text(widget.session.role.replaceAll('_', ' '),
        style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 16)),
      const Divider(height: 25),
      Text('Company ID', style: Theme.of(context).textTheme.labelMedium),
      SelectableText(widget.session.companyId),
      const Divider(height: 25),
      Text(owner ? 'Company-wide staff scope' : 'Assigned branches',
        style: const TextStyle(color: BatlokoaDesign.navy,
          fontWeight: FontWeight.w700)),
      for (final branch in widget.session.branchIds)
        Text('Branch ID: ' + branch),
      if (owner) ...[
        const SizedBox(height: 12),
        const Text('Financial approvals and client creation are not enabled '
          'in this pilot.', style: TextStyle(color: BatlokoaDesign.silver,
            height: 1.5)),
      ],
    ])),
    const SizedBox(height: 24),
    SizedBox(height: 52, child: FilledButton.icon(
      onPressed: widget.busy ? null : _signOut,
      icon: const Icon(Icons.logout_rounded),
      label: const Text('Sign out securely'))),
  ]);

  @override
  Widget build(BuildContext context) {
    final availableWidth = MediaQuery.sizeOf(context).width;
    final wide = availableWidth >= 820;

    const destinations = <NavigationDestination>[
      NavigationDestination(icon: Icon(Icons.home_outlined),
        selectedIcon: Icon(Icons.home_rounded), label: 'Home'),
      NavigationDestination(icon: Icon(Icons.people_outline),
        selectedIcon: Icon(Icons.people_rounded), label: 'Clients'),
      NavigationDestination(icon: Icon(Icons.badge_outlined),
        selectedIcon: Icon(Icons.badge_rounded), label: 'Team'),
      NavigationDestination(icon: Icon(Icons.person_outline),
        selectedIcon: Icon(Icons.person_rounded), label: 'Account'),
      if (lendingAvailable)
        NavigationDestination(icon: Icon(Icons.account_balance_outlined),
          selectedIcon: Icon(Icons.account_balance), label: 'Loans'),
    ];
    return Scaffold(
      appBar: AppBar(
        backgroundColor: BatlokoaDesign.primaryDark,
        foregroundColor: Colors.white,
        titleSpacing: 17,
        title: const Row(children: [
          DecoratedBox(decoration: BoxDecoration(
            color: Colors.white,
            borderRadius: BorderRadius.all(Radius.circular(12))),
            child: Padding(padding: EdgeInsets.all(5),
              child: BatlokoaLogo(size: 33))),
          SizedBox(width: 11),
          Expanded(child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text('BATLOKOA',
                style: TextStyle(fontWeight: FontWeight.w900,
                  letterSpacing: 1.3, fontSize: 15)),
              Text('FINANCIAL SERVICES',
                style: TextStyle(fontWeight: FontWeight.w500,
                  letterSpacing: 1.4, color: Color(0xFFFFE8EA), fontSize: 9)),
            ],
          )),
        ]),
        actions: [IconButton(
          key: const Key('staff-logout'), tooltip: 'Sign out',
          onPressed: widget.busy ? null : _signOut,
          icon: const Icon(Icons.logout_outlined))],
      ),
      body: SafeArea(child: Row(children: [
        if (wide && lendingAvailable) workspaceNavigation(true, destinations),
        if (wide && !lendingAvailable) NavigationRail(selectedIndex: tab,
          extended: availableWidth >= 1200,
          labelType: availableWidth >= 1200 ? NavigationRailLabelType.none : NavigationRailLabelType.all,
          selectedIconTheme: const IconThemeData(color: BatlokoaDesign.primaryDark),
          selectedLabelTextStyle: const TextStyle(color: BatlokoaDesign.primaryDark, fontWeight: FontWeight.w700),
          onDestinationSelected: selectTab,
          destinations: const [
            NavigationRailDestination(icon: Icon(Icons.home_outlined),
              label: Text('Home')),
            NavigationRailDestination(icon: Icon(Icons.people_outline),
              label: Text('Clients')),
            NavigationRailDestination(icon: Icon(Icons.badge_outlined),
              label: Text('Team')),
            NavigationRailDestination(icon: Icon(Icons.person_outline),
              label: Text('Account')),
          ]),
        Expanded(child: Column(children: [
          if (!wide && lendingAvailable) workspaceNavigation(false, destinations),
          Expanded(child: IndexedStack(index: tab, children: [
            home(), clients(), team(), account(),
            if (lendingAvailable)
              tab == _lendingTab ? _lending.build() : const SizedBox.shrink(),
          ])),
        ])),
      ])),
      bottomNavigationBar: wide ? null : DecoratedBox(
        decoration: const BoxDecoration(
          border: Border(top: BorderSide(color: Color(0xFFE4EAF1)))),
        child: NavigationBar(key: const Key('staff-bottom-navigation'),
          height: BfsResponsive.navigationHeight(context),
          selectedIndex: tab,
          onDestinationSelected: selectTab,
          destinations: destinations)),
    );
  }
}

