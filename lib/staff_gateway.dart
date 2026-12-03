import 'dart:convert';
import 'staff_location_capture.dart';
import 'package:http/http.dart' as http;

/// A read-only Batlokoa staff session snapshot. All values are returned by the
/// verified backend, never selected or asserted by the mobile user.
class StaffSession {
  final String role;
  final String companyId;
  final List<String> branchIds;
  final bool companyWide;
  const StaffSession({
    required this.role, required this.companyId,
    required this.branchIds, required this.companyWide,
  });

  factory StaffSession.fromJson(Map<String, dynamic> json) {
    if (json['authenticated'] != true ||
        json['role'] is! String || json['company_id'] is! String ||
        json['branch_ids'] is! List ||
        !(json['branch_ids'] as List).every((e) => e is String)) {
      throw const FormatException('Untrusted employee session response');
    }
    return StaffSession(
      role: json['role'] as String,
      companyId: json['company_id'] as String,
      branchIds: List<String>.unmodifiable(
          (json['branch_ids'] as List).cast<String>()),
      companyWide: json['company_wide_scope'] == true,
    );
  }
}

/// Minimal directory row, containing no borrower identity documents or balances.
class StaffClient {
  final String accountId;
  final String accountReference;
  final String companyId;
  final String? branchId;
  final String fullName;
  final String status;

  const StaffClient({
    required this.accountId,
    required this.accountReference,
    required this.companyId,
    required this.branchId,
    required this.fullName,
    required this.status,
  });

  factory StaffClient.fromJson(Map<String, dynamic> json) {
    String requiredValue(String key) {
      final value = json[key];
      if (value is! String || value.trim().isEmpty || value.length > 200) {
        throw const FormatException('Invalid client directory response');
      }
      return value;
    }
    final branch = json['branch_id'];
    if (branch != null && (branch is! String || branch.isEmpty)) {
      throw const FormatException('Invalid client branch');
    }
    return StaffClient(
      accountId: requiredValue('account_id'),
      accountReference: requiredValue('account_reference'),
      companyId: requiredValue('company_id'),
      branchId: branch as String?,
      fullName: requiredValue('full_name'),
      status: requiredValue('status'),
    );
  }
}

/// Review only. This deliberately cannot grant permission to submit a client.
class StaffRegistrationPreflight {
  final bool identityReviewRequired;
  final String branchId;
  final List<String> reasons;

  const StaffRegistrationPreflight({
    required this.identityReviewRequired,
    required this.branchId,
    required this.reasons,
  });

  factory StaffRegistrationPreflight.fromJson(Map<String, dynamic> json) {
    if (json['validated'] != true ||
        json['can_submit'] != false ||
        json['identity_review_required'] != true ||
        json['branch_id'] is! String ||
        json['reasons'] is! List ||
        !(json['reasons'] as List).every((v) => v is String)) {
      throw const FormatException('Untrusted registration preflight response');
    }
    return StaffRegistrationPreflight(
      identityReviewRequired: true,
      branchId: json['branch_id'] as String,
      reasons: List<String>.unmodifiable((json['reasons'] as List).cast<String>()),
    );
  }
}

abstract class StaffGateway {
  Future<StaffSession?> session();
  Future<StaffSession> login(String phone, String password);
  Future<void> logout();
  Future<StaffRegistrationPreflight> validateRegistration(Map<String, dynamic> draft);
  Future<List<StaffClient>> findClients({String search = '', String? branchId, int limit = 30});
}

/// Optional extension for LoanHub employees with second-factor verification.
/// Existing staff gateway implementations remain compatible.
abstract class StaffSecondFactorGateway {
  Future<StaffSession> loginWithSecondFactor(
    String phone,
    String password, {
    String? otp,
    String? recoveryCode,
  });
}

/// Optional location-aware login; the server still verifies branch membership.
abstract class StaffLocationLoginGateway {
  Future<StaffSession> loginWithLocation(String phone, String password, {
    String? otp, String? recoveryCode,
    String? branchId, required StaffLocationCapture capture,
  });
}

/// Registration release state from LoanHub; never authorizes a write.
class StaffRegistrationReadiness {
  final bool registrationAvailable;
  final bool canCreateClient;
  final bool requiresIdentityApproval;
  final bool requiresReleaseApproval;

  const StaffRegistrationReadiness({
    required this.registrationAvailable, required this.canCreateClient,
    required this.requiresIdentityApproval, required this.requiresReleaseApproval,
  });

  factory StaffRegistrationReadiness.fromJson(Map<String, dynamic> data) {
    final available = data['registration_available'];
    if (available is! bool ||
        data['can_create_client'] is! bool ||
        data['can_create_client'] != available ||
        data['reason_code'] != (available
            ? 'NEW_ONLY_REGISTRATION_AVAILABLE'
            : 'NEW_ONLY_REGISTRATION_NOT_RELEASED') ||
        (available && (data['requires_identity_migration_approval'] != false ||
            data['requires_independent_release_approval'] != false)) ||
        data['requires_identity_migration_approval'] is! bool ||
        data['requires_independent_release_approval'] is! bool) {
      throw const FormatException('Untrusted LoanHub registration status');
    }
    return StaffRegistrationReadiness(
      registrationAvailable: available, canCreateClient: available,
      requiresIdentityApproval:
          data['requires_identity_migration_approval'] as bool,
      requiresReleaseApproval:
          data['requires_independent_release_approval'] as bool,
    );
  }
}

abstract class StaffRegistrationReadinessGateway {
  Future<StaffRegistrationReadiness> registrationReadiness();
}

/// Independent server-side duplicate screening before any client form step.
/// A no-match is only a candidate, never an authorization to create a client.
class StaffNationalIdCheck {
  final bool mayContinuePreparation;
  final String status;
  const StaffNationalIdCheck({
    required this.mayContinuePreparation, required this.status,
  });

  factory StaffNationalIdCheck.fromJson(Map<String, dynamic> data) {
    final status = data['status'];
    final candidate = data['may_continue_preparation'];
    if ((status != 'existing_or_review' && status != 'candidate_only') ||
        candidate is! bool ||
        candidate != (status == 'candidate_only') ||
        data['registration_authorized'] != false ||
        data['human_review_required'] != true) {
      throw const FormatException('Untrusted identity review response');
    }
    return StaffNationalIdCheck(
      mayContinuePreparation: candidate, status: status as String);
  }
}

abstract class StaffNationalIdGateway {
  Future<StaffNationalIdCheck> checkNationalId({
    required String nationalId, required String branchId,
  });
}

abstract class StaffRegistrationBranchGateway {
  Future<List<Map<String, String>>> registrationBranches();
}

/// Read-only options are sourced from LoanHub, not browser constants.
abstract class StaffRegistrationEmployerGateway {
  Future<List<Map<String, String>>> registrationEmployers();
}

/// Server-confirmed registration receipt, with no client PII.
class StaffCreatedClientReceipt {
  final String clientAccountId;
  final bool replayed;
  const StaffCreatedClientReceipt({
    required this.clientAccountId, required this.replayed,
  });

  factory StaffCreatedClientReceipt.fromJson(Map<String, dynamic> data) {
    final id = data['client_account_id'];
    if (data.length != 3 ||
        !data.containsKey('registered') ||
        !data.containsKey('client_account_id') ||
        !data.containsKey('replayed') ||
        data['registered'] != true || id is! String ||
        !RegExp(r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$').hasMatch(id) ||
        data['replayed'] is! bool) {
      throw const FormatException('Untrusted client registration confirmation');
    }
    return StaffCreatedClientReceipt(
      clientAccountId: id, replayed: data['replayed'] as bool,
    );
  }
}

/// Staged transport only. The production Save Client button remains disabled.
abstract class StaffNewClientCreationGateway {
  Future<StaffCreatedClientReceipt> createNewClient({
    required Map<String, dynamic> completePayload,
    required String idempotencyKey,
  });
}

/// Owner-only staff management, separate from client registration.
abstract class OwnerStaffManagementGateway {
  Future<List<Map<String, dynamic>>> ownerBranches();
  Future<List<Map<String, dynamic>>> ownerStaff();
  Future<String> createStaffAccount(Map<String, dynamic> draft);
}

class StaffAttendanceSession {
  final int id;
  final String branchId;
  final DateTime clockedInAt;
  final DateTime? clockedOutAt;
  const StaffAttendanceSession(this.id, this.branchId, this.clockedInAt, this.clockedOutAt);

  factory StaffAttendanceSession.fromJson(Map<String, dynamic> data) {
    final id = data['session_id'];
    final branch = data['branch_id'];
    final start = data['clocked_in_at'];
    final end = data['clocked_out_at'];
    if (id is! int || id <= 0 || branch is! String || branch.isEmpty ||
        start is! String || (end != null && end is! String)) {
      throw const FormatException('Invalid attendance session');
    }
    final opened = DateTime.parse(start);
    final closed = end == null ? null : DateTime.parse(end as String);
    if (!opened.isUtc || (closed != null && (!closed.isUtc || closed.isBefore(opened)))) {
      throw const FormatException('Invalid attendance time');
    }
    return StaffAttendanceSession(id, branch, opened, closed);
  }
}

abstract class StaffAttendanceGateway {
  Future<StaffAttendanceSession?> attendanceStatus();
  Future<List<StaffAttendanceSession>> attendanceHistory({int limit = 30, int? before});
  Future<void> recordAttendance(String branchId, StaffLocationCapture capture, {required bool clockIn});
}

enum StaffPerimeterReading { inside, outside, unverified }

class StaffMonitorReceipt {
  final int sessionId;
  final StaffPerimeterReading reading;
  final StaffPerimeterReading lastConfirmed;
  final DateTime observedAt;
  final bool transitionRecorded;
  const StaffMonitorReceipt(this.sessionId, this.reading, this.lastConfirmed,
      this.observedAt, this.transitionRecorded);
}

abstract class StaffMonitoringGateway {
  Future<StaffMonitorReceipt> submitObservation(
      StaffAttendanceSession session, StaffLocationCapture capture);
}

class OwnerAttendanceAlert {
  final int id;
  final int sessionId;
  final String employeeId;
  final String branchId;
  final String eventType;
  final DateTime observedAt;
  final String? employeeName;
  final String? branchName;
  const OwnerAttendanceAlert(this.id, this.sessionId, this.employeeId,
      this.branchId, this.eventType, this.observedAt,
      {this.employeeName, this.branchName});
}

class OwnerAttendanceAlertPage {
  final List<OwnerAttendanceAlert> alerts;
  final int nextAfter;
  final bool hasMore;
  const OwnerAttendanceAlertPage(this.alerts, this.nextAfter, this.hasMore);
}

class OwnerDailyAttendanceBranch {
  final String branchId;
  final int employeesWithRecords, openSessions, closedSessions, recordedSeconds;
  final String? branchName;
  const OwnerDailyAttendanceBranch(this.branchId, this.employeesWithRecords,
      this.openSessions, this.closedSessions, this.recordedSeconds, {this.branchName});
}

class OwnerPunctualityRow {
  final String employeeId, status;
  final String? employeeName;
  final DateTime? startsAt, endsAt, firstClockIn;
  final int? graceMinutes, secondsAfterStart;
  const OwnerPunctualityRow(this.employeeId, this.status, this.employeeName,
      this.startsAt, this.endsAt, this.firstClockIn, this.graceMinutes, this.secondsAfterStart);
}

class OwnerPunctualityPage {
  final List<OwnerPunctualityRow> rows;
  final String? nextAfter;
  const OwnerPunctualityPage(this.rows, this.nextAfter);
}

abstract class OwnerPunctualityGateway {
  Future<OwnerPunctualityPage> punctuality(String workDate, {String? after, int limit = 50});
}

class OwnerMonthlyAttendanceRow {
  final String employeeId;
  final String? employeeName;
  final int branchesWithRecords, openSessions, closedSessions, recordedSeconds;
  const OwnerMonthlyAttendanceRow(this.employeeId, this.employeeName,
      this.branchesWithRecords, this.openSessions, this.closedSessions, this.recordedSeconds);
}

class OwnerMonthlyAttendancePage {
  final List<OwnerMonthlyAttendanceRow> rows;
  final String? nextAfter;
  const OwnerMonthlyAttendancePage(this.rows, this.nextAfter);
}

class OwnerMonthlyPunctualityRow {
  final String employeeId;
  final String? employeeName;
  final Map<String, int> counts;
  const OwnerMonthlyPunctualityRow(this.employeeId, this.employeeName, this.counts);
}

class OwnerMonthlyPunctualityPage {
  final List<OwnerMonthlyPunctualityRow> rows;
  final String? nextAfter;
  const OwnerMonthlyPunctualityPage(this.rows, this.nextAfter);
}

abstract class OwnerMonthlyPunctualityGateway {
  Future<OwnerMonthlyPunctualityPage> monthlyPunctuality(String month, {String? after, int limit = 50});
}

abstract class OwnerMonthlyExportGateway {
  Future<List<int>> monthlyExport(String month, String format);
}

abstract class OwnerMonthlyAttendanceGateway {
  Future<OwnerMonthlyAttendancePage> monthlyAttendance(String month, {String? after, int limit = 50});
}

abstract class OwnerAttendanceReportGateway {
  Future<List<OwnerDailyAttendanceBranch>> dailyAttendanceSummary(String workDate);
}

abstract class OwnerAttendanceInboxGateway {
  Future<OwnerAttendanceAlertPage> attendanceAlerts({int after = 0, int limit = 50});
}

class OwnerAccessEvent {
  final String id, employeeId, eventType;
  final String? branchId, employeeName, branchName;
  final DateTime observedAt;
  const OwnerAccessEvent(this.id, this.employeeId, this.eventType,
      this.observedAt, {this.branchId, this.employeeName, this.branchName});
}

class OwnerAccessCursor {
  final String observedAt, eventId;
  const OwnerAccessCursor(this.observedAt, this.eventId);
}

class OwnerAccessEventPage {
  final List<OwnerAccessEvent> events;
  final OwnerAccessCursor? nextBefore;
  const OwnerAccessEventPage(this.events, this.nextBefore);
  bool get hasMore => nextBefore != null;
}

abstract class OwnerAccessInboxGateway {
  Future<OwnerAccessEventPage> accessEvents({OwnerAccessCursor? before, int limit = 50});
}


class StaffAttendanceNotification {
  final String key, employeeId, eventType;
  final DateTime observedAt, createdAt;
  final DateTime? expiresAt, readAt;
  const StaffAttendanceNotification(this.key, this.employeeId, this.eventType,
      this.observedAt, this.createdAt, this.expiresAt, this.readAt);
}

class StaffNotificationCursor {
  final String createdAt, key;
  const StaffNotificationCursor(this.createdAt, this.key);
}

class StaffNotificationPage {
  final List<StaffAttendanceNotification> notifications;
  final StaffNotificationCursor? nextBefore;
  const StaffNotificationPage(this.notifications, this.nextBefore);
}

abstract class StaffNotificationGateway {
  Future<StaffNotificationPage> attendanceNotifications(
      {StaffNotificationCursor? before, int limit = 50});
}

class OwnerRosterEmployee {
  final String employeeId, role;
  final String? name;
  const OwnerRosterEmployee(this.employeeId, this.role, this.name);
}

abstract class OwnerRosterEmployeeGateway {
  Future<List<OwnerRosterEmployee>> rosterEmployees();
}

class OwnerWorkRosterRow {
  final String employeeId, recordedBy;
  final bool scheduledToWork;
  final DateTime recordedAt;
  const OwnerWorkRosterRow(this.employeeId, this.scheduledToWork,
      this.recordedBy, this.recordedAt);
}

class OwnerWorkRosterPage {
  final List<OwnerWorkRosterRow> rows;
  final String? nextAfter;
  const OwnerWorkRosterPage(this.rows, this.nextAfter);
}

class OwnerWorkShift {
  final String employeeId;
  final DateTime startsAt, endsAt;
  final int graceMinutes;
  const OwnerWorkShift(this.employeeId, this.startsAt, this.endsAt, this.graceMinutes);
}

class OwnerWorkShiftPage {
  final List<OwnerWorkShift> rows;
  final String? nextAfter;
  const OwnerWorkShiftPage(this.rows, this.nextAfter);
}

abstract class OwnerWorkShiftGateway {
  Future<OwnerWorkShiftPage> workShifts(String workDate, {String? after, int limit = 50});
  Future<bool> setWorkShift(String employeeId, String workDate, {
    required DateTime startsAt, required DateTime endsAt, required int graceMinutes});
}

abstract class OwnerWorkRosterGateway {
  Future<OwnerWorkRosterPage> workRoster(String workDate, {String? after, int limit = 50});
  Future<bool> setWorkDay(String employeeId, String workDate, {required bool scheduledToWork});
}

abstract class StaffBranchLocationGateway {
  Future<int> registerBranchLocation(String branchId, StaffLocationCapture capture);
}

/// Explicitly disabled until a reviewed same-origin BFF client is installed.
/// Unlike the legacy customer preview, this never simulates signing in.
class DisabledStaffGateway implements StaffGateway {
  const DisabledStaffGateway();

  @override
  Future<StaffSession?> session() async => null;

  @override
  Future<StaffSession> login(String phone, String password) async =>
      throw StateError('Employee sign-in has not been configured');


  @override
  Future<StaffRegistrationPreflight> validateRegistration(Map<String, dynamic> draft) async =>
      throw StateError('Registration preflight is not configured');

  @override
  Future<void> logout() async {}

  @override
  Future<List<StaffClient>> findClients({String search = '', String? branchId, int limit = 30}) async =>
      throw StateError('Employee client directory is not configured');
}

/// Browser-compatible session gateway. Must be used on the approved HTTPS
/// Batlokoa origin; never transmit credentials to an arbitrary URL.
class SameOriginStaffGateway implements StaffGateway, StaffSecondFactorGateway, OwnerStaffManagementGateway, StaffNationalIdGateway, StaffRegistrationReadinessGateway, StaffRegistrationEmployerGateway, StaffRegistrationBranchGateway, StaffNewClientCreationGateway, StaffBranchLocationGateway, StaffAttendanceGateway, StaffMonitoringGateway, OwnerAttendanceInboxGateway, StaffLocationLoginGateway, OwnerAccessInboxGateway, OwnerWorkRosterGateway, OwnerRosterEmployeeGateway, StaffNotificationGateway, OwnerAttendanceReportGateway, OwnerWorkShiftGateway, OwnerPunctualityGateway, OwnerMonthlyAttendanceGateway, OwnerMonthlyPunctualityGateway, OwnerMonthlyExportGateway {
  final http.Client client;
  final Uri origin;
  final String? Function()? csrfToken;
  final bool browserManagedOrigin;
  SameOriginStaffGateway({required this.client, required this.origin,
      this.csrfToken, this.browserManagedOrigin = false}) {
    if (origin.scheme != 'https' || origin.host.isEmpty ||
        origin.path.isNotEmpty || origin.hasQuery ||
        origin.hasFragment || origin.userInfo.isNotEmpty) {
      throw ArgumentError('Approved HTTPS origin is required');
    }
  }

  Uri _url(String path) => origin.resolve(path);

  Future<StaffSession?>? _sessionInFlight;
  int _sessionGeneration = 0;

  void _invalidateSessionRequests() {
    _sessionGeneration++;
    _sessionInFlight = null;
  }

  @override
  Future<StaffSession?> session() {
    final pending = _sessionInFlight;
    if (pending != null) return pending;
    final generation = _sessionGeneration;
    late final Future<StaffSession?> operation;
    operation = _readSession(generation).whenComplete(() {
      if (identical(_sessionInFlight, operation)) {
        _sessionInFlight = null;
      }
    });
    _sessionInFlight = operation;
    return operation;
  }

  Future<StaffSession?> _readSession(int generation) async {
    final res = await client.get(_url('/api/v1/staff/session'),
        headers: {'Accept': 'application/json', 'Cache-Control': 'no-store'});
    if (generation != _sessionGeneration) {
      throw StateError('Session changed during verification');
    }
    if (res.statusCode == 401) return null;
    if (res.statusCode == 503) {
      final Object? body;
      try {
        body = jsonDecode(res.body);
      } on FormatException {
        throw StateError('Session temporarily unavailable');
      }
      if (body is Map<String, dynamic> &&
          body['code'] == 'STAFF_LOGIN_DISABLED') return null;
      throw StateError('Session temporarily unavailable');
    }
    if (res.statusCode != 200) throw StateError('Session unavailable');
    return StaffSession.fromJson(
        jsonDecode(res.body) as Map<String, dynamic>);
  }

  @override
  Future<StaffSession> login(String phone, String password) =>
      loginWithSecondFactor(phone, password);

  @override
  Future<StaffSession> loginWithSecondFactor(
    String phone,
    String password, {
    String? otp,
    String? recoveryCode,
  }) => _login(phone, password, otp: otp, recoveryCode: recoveryCode);

  @override
  Future<StaffSession> loginWithLocation(String phone, String password, {
    String? otp, String? recoveryCode,
    String? branchId, required StaffLocationCapture capture,
  }) {
    if ((branchId != null && !RegExp(r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$').hasMatch(branchId)) ||
        !capture.isUsableAt(DateTime.now())) {
      throw StateError('Fresh location and valid optional branch required');
    }
    return _login(phone, password, otp: otp, recoveryCode: recoveryCode,
      location: {
        if (branchId != null) 'branch_id': branchId,
        'latitude': capture.latitude,
        'longitude': capture.longitude,
        'accuracy_m': capture.accuracyM,
        'captured_at': capture.capturedAt.toUtc().toIso8601String(),
      });
  }

  Future<StaffSession> _login(String phone, String password, {
    String? otp, String? recoveryCode, Map<String, dynamic>? location,
  }) async {
    if (otp != null && recoveryCode != null) {
      throw ArgumentError('Select either an authenticator code or recovery code');
    }
    _invalidateSessionRequests();
    final generation = _sessionGeneration;
    final res = await client.post(_url('/api/v1/staff/login'),
        headers: {'Content-Type': 'application/json',
                  'Accept': 'application/json',
                  if (!browserManagedOrigin) 'Origin': origin.toString()},
        body: jsonEncode({
          'phone': phone,
          'password': password,
          if (otp != null) 'otp': otp,
          if (recoveryCode != null) 'recovery_code': recoveryCode,
          if (location != null) 'location': location,
        }));
    if (res.statusCode != 200) throw StateError('Employee sign-in was denied');
    if (generation != _sessionGeneration) {
      throw StateError('Session changed during sign-in');
    }
    _invalidateSessionRequests();
    // Login response is not sufficient authorization: revalidate via session.
    final verified = await session();
    if (verified == null) throw StateError('Employee session unavailable');
    return verified;
  }

  @override
  Future<List<StaffClient>> findClients({
    String search = '', String? branchId, int limit = 30,
  }) async {
    if (search.length > 120 || limit < 1 || limit > 100 ||
        (branchId != null && branchId.trim().isEmpty)) {
      throw ArgumentError('Invalid client directory filters');
    }
    final query = <String, String>{
      'search': search.trim(),
      'limit': '$limit',
      if (branchId != null) 'branch_id': branchId,
    };
    final uri = _url('/api/v1/staff/clients')
        .replace(queryParameters: query);
    final res = await client.get(uri, headers: {
      'Accept': 'application/json',
      'Cache-Control': 'no-store',
    });
    if (res.statusCode == 401) {
      throw StateError('Employee session expired. Sign in again.');
    }
    if (res.statusCode != 200 || res.bodyBytes.length > 262144) {
      throw StateError('Client directory is unavailable');
    }
    final parsed = jsonDecode(res.body);
    if (parsed is! Map<String, dynamic> ||
        parsed['clients'] is! List ||
        (parsed['clients'] as List).length > limit) {
      throw const FormatException('Unexpected client directory response');
    }
    final clients = <StaffClient>[];
    final seen = <String>{};
    for (final item in parsed['clients'] as List) {
      if (item is! Map<String, dynamic>) {
        throw const FormatException('Unexpected client directory record');
      }
      final row = StaffClient.fromJson(item);
      if (!seen.add(row.accountId)) {
        throw const FormatException('Duplicate client directory record');
      }
      clients.add(row);
    }
    return List<StaffClient>.unmodifiable(clients);
  }

  @override
  Future<List<Map<String, String>>> registrationBranches() async {
    final response = await client.get(
      _url('/api/v1/staff/clients/registration-branches'),
      headers: {'Accept': 'application/json', 'Cache-Control': 'no-store'},
    );
    if (response.statusCode != 200 || response.bodyBytes.length > 131072) {
      throw StateError('LoanHub branch directory unavailable');
    }
    final parsed = jsonDecode(response.body);
    if (parsed is! Map<String, dynamic> ||
        parsed['branches'] is! List || (parsed['branches'] as List).length > 100) {
      throw const FormatException('Invalid registration branches');
    }
    final rows = <Map<String, String>>[];
    final ids = <String>{};
    for (final value in parsed['branches'] as List) {
      if (value is! Map<String, dynamic> || value['id'] is! String ||
          value['name'] is! String) {
        throw const FormatException('Invalid authorized branch');
      }
      final id = value['id'] as String;
      final name = value['name'] as String;
      if (id.isEmpty || name.isEmpty || !ids.add(id)) {
        throw const FormatException('Untrusted branch directory');
      }
      rows.add({'id': id, 'name': name});
    }
    return List<Map<String, String>>.unmodifiable(rows);
  }

  @override
  Future<List<Map<String, String>>> registrationEmployers() async {
    final response = await client.get(
      _url('/api/v1/staff/clients/registration-employers'),
      headers: {'Accept': 'application/json', 'Cache-Control': 'no-store'},
    );
    if (response.statusCode != 200 || response.bodyBytes.length > 131072) {
      throw StateError('LoanHub employer directory unavailable');
    }
    final data = jsonDecode(response.body);
    if (data is! Map<String, dynamic> || data['employers'] is! List ||
        (data['employers'] as List).length > 500) {
      throw const FormatException('Invalid employer directory');
    }
    final result = <Map<String, String>>[];
    final seen = <String>{};
    for (final row in data['employers'] as List) {
      if (row is! Map<String, dynamic> || row['id'] is! String ||
          row['code'] is! String || row['name'] is! String) {
        throw const FormatException('Invalid employer option');
      }
      final id = row['id'] as String;
      final code = row['code'] as String;
      final name = row['name'] as String;
      if (id.isEmpty || code.isEmpty || name.isEmpty || !seen.add(id)) {
        throw const FormatException('Duplicate or empty employer option');
      }
      result.add({'id': id, 'code': code, 'name': name});
    }
    return List<Map<String, String>>.unmodifiable(result);
  }

  @override
  Future<StaffRegistrationReadiness> registrationReadiness() async {
    final response = await client.get(
      _url('/api/v1/staff/clients/registration-readiness'),
      headers: {'Accept': 'application/json', 'Cache-Control': 'no-store'},
    );
    if (response.statusCode != 200 || response.bodyBytes.length > 4096) {
      throw StateError('LoanHub registration release status unavailable');
    }
    final body = jsonDecode(response.body);
    if (body is! Map<String, dynamic>) {
      throw const FormatException('Invalid release status response');
    }
    return StaffRegistrationReadiness.fromJson(body);
  }

  @override
  Future<StaffNationalIdCheck> checkNationalId({
    required String nationalId, required String branchId,
  }) async {
    final csrf = csrfToken?.call();
    if (csrf == null || csrf.isEmpty) {
      throw StateError('Identity check requires a secure staff session');
    }
    final trimmedId = nationalId.trim();
    if (trimmedId.length < 4 || trimmedId.length > 100 ||
        branchId.trim().isEmpty) {
      throw ArgumentError('Valid national ID and authorized branch required');
    }
    // Never put national ID in a URL, query string, console or browser storage.
    final response = await client.post(
      _url('/api/v1/staff/clients/national-id-check'),
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'Cache-Control': 'no-store',
        'x-csrf-token': csrf,
        if (!browserManagedOrigin) 'Origin': origin.toString(),
      },
      body: jsonEncode({
        'national_id': trimmedId, 'branch_id': branchId,
      }),
    );
    if (response.statusCode != 200 || response.bodyBytes.length > 2048) {
      throw StateError('Identity screening unavailable or access denied');
    }
    final body = jsonDecode(response.body);
    if (body is! Map<String, dynamic>) {
      throw const FormatException('Invalid identity screening response');
    }
    return StaffNationalIdCheck.fromJson(body);
  }

  @override
  Future<StaffRegistrationPreflight> validateRegistration(
      Map<String, dynamic> draft) async {
    final csrf = csrfToken?.call();
    if (csrf == null || csrf.isEmpty) {
      throw StateError('Registration validation requires CSRF proof');
    }
    final response = await client.post(
      _url('/api/v1/staff/clients/registration-preflight'),
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'Cache-Control': 'no-store',
        'x-csrf-token': csrf,
        if (!browserManagedOrigin) 'Origin': origin.toString(),
      },
      body: jsonEncode(draft),
    );
    if (response.statusCode != 200 || response.bodyBytes.length > 16384) {
      throw StateError('Registration validation unavailable or denied');
    }
    final data = jsonDecode(response.body);
    if (data is! Map<String, dynamic>) {
      throw const FormatException('Unexpected preflight response');
    }
    return StaffRegistrationPreflight.fromJson(data);
  }

  @override
  Future<StaffCreatedClientReceipt> createNewClient({
    required Map<String, dynamic> completePayload,
    required String idempotencyKey,
  }) async {
    final csrf = csrfToken?.call();
    if (csrf == null || csrf.isEmpty) {
      throw StateError('Client registration requires secure staff CSRF proof');
    }
    if (!RegExp(r'^[A-Za-z0-9_.-]{16,128}$').hasMatch(idempotencyKey)) {
      throw ArgumentError('Valid registration idempotency key required');
    }
    if (completePayload['branch_id'] is! String ||
        (completePayload['branch_id'] as String).isEmpty ||
        completePayload.containsKey('company_id') ||
        completePayload.containsKey('user_id') ||
        completePayload.containsKey('role') ||
        completePayload.containsKey('independently_approved_release')) {
      throw ArgumentError('Invalid client registration scope');
    }
    final response = await client.post(
      _url('/api/v1/staff/clients/register'),
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'Cache-Control': 'no-store',
        'x-csrf-token': csrf,
        'idempotency-key': idempotencyKey,
        if (!browserManagedOrigin) 'Origin': origin.toString(),
      },
      body: jsonEncode(completePayload),
    );
    if (response.statusCode == 503) {
      throw StateError('Permanent client registration is not yet released');
    }
    if (response.statusCode != 201 || response.bodyBytes.length > 4096) {
      throw StateError('Client registration was not confirmed by LoanHub');
    }
    final data = jsonDecode(response.body);
    if (data is! Map<String, dynamic>) {
      throw const FormatException('Unexpected registration confirmation');
    }
    return StaffCreatedClientReceipt.fromJson(data);
  }

  @override
  Future<int> registerBranchLocation(String branchId, StaffLocationCapture capture) async {
    final csrf = csrfToken?.call();
    if (csrf == null || csrf.isEmpty ||
        !RegExp(r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$').hasMatch(branchId) ||
        !capture.isUsableAt(DateTime.now())) {
      throw StateError('Fresh location and secure owner session required');
    }
    final request = http.Request('POST',
        _url('/api/v1/staff/manage/branches/$branchId/location'))
      ..followRedirects = false
      ..headers.addAll({
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'Cache-Control': 'no-store',
        'x-csrf-token': csrf,
        if (!browserManagedOrigin) 'Origin': origin.toString(),
      })
      ..body = jsonEncode(capture.registrationPayload());
    final response = await http.Response.fromStream(await client.send(request));
    if (response.statusCode != 201 || response.bodyBytes.length > 4096) {
      throw StateError('Branch location registration was not confirmed');
    }
    final data = jsonDecode(response.body);
    if (data is! Map<String, dynamic> || data['registered'] != true ||
        data['radius_m'] != 10 || data['revision_id'] is! int ||
        (data['revision_id'] as int) <= 0) {
      throw const FormatException('Invalid registration receipt');
    }
    return data['revision_id'] as int;
  }

  Future<Map<String, dynamic>> _attendanceRead(String path, {Map<String, String>? query}) async {
    final uri = _url(path).replace(queryParameters: query);
    final response = await client.get(uri, headers: {
      'Accept': 'application/json', 'Cache-Control': 'no-store',
    });
    if (response.statusCode != 200 || response.bodyBytes.length > 65536) {
      throw StateError('Attendance information unavailable');
    }
    final data = jsonDecode(response.body);
    if (data is! Map<String, dynamic>) {
      throw const FormatException('Invalid attendance response');
    }
    return data;
  }

  @override
  Future<StaffAttendanceSession?> attendanceStatus() async {
    final data = await _attendanceRead('/api/v1/staff/attendance/status');
    final session = data['session'];
    if (data['clocked_in'] == false && session == null) return null;
    if (data['clocked_in'] != true || session is! Map<String, dynamic>) {
      throw const FormatException('Invalid attendance status');
    }
    final row = StaffAttendanceSession.fromJson(session);
    if (row.clockedOutAt != null) throw const FormatException('Session already closed');
    return row;
  }

  @override
  Future<List<StaffAttendanceSession>> attendanceHistory({int limit = 30, int? before}) async {
    if (limit < 1 || limit > 100 || (before != null && before <= 0)) {
      throw ArgumentError('Invalid attendance pagination');
    }
    final data = await _attendanceRead('/api/v1/staff/attendance/history',
        query: {'limit': '$limit', if (before != null) 'before': '$before'});
    final rows = data['sessions'];
    if (rows is! List || rows.length > limit) {
      throw const FormatException('Invalid attendance history');
    }
    final result = <StaffAttendanceSession>[];
    int? previous = before;
    for (final row in rows) {
      if (row is! Map<String, dynamic>) throw const FormatException('Invalid attendance row');
      final item = StaffAttendanceSession.fromJson(row);
      if (previous != null && item.id >= previous) {
        throw const FormatException('Invalid attendance ordering');
      }
      previous = item.id;
      result.add(item);
    }
    return List<StaffAttendanceSession>.unmodifiable(result);
  }

  @override
  Future<void> recordAttendance(String branchId, StaffLocationCapture capture, {required bool clockIn}) async {
    final csrf = csrfToken?.call();
    if (csrf == null || csrf.isEmpty || !capture.isUsableAt(DateTime.now()) ||
        !RegExp(r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$').hasMatch(branchId)) {
      throw StateError('Fresh precise location and secure staff session required');
    }
    final endpoint = clockIn ? 'clock-in' : 'clock-out';
    final request = http.Request('POST', _url('/api/v1/staff/attendance/$endpoint'))
      ..followRedirects = false
      ..headers.addAll({
        'Content-Type': 'application/json', 'Accept': 'application/json',
        'Cache-Control': 'no-store', 'x-csrf-token': csrf,
        if (!browserManagedOrigin) 'Origin': origin.toString(),
      })
      ..body = jsonEncode({
        'branch_id': branchId, 'latitude': capture.latitude,
        'longitude': capture.longitude, 'accuracy_m': capture.accuracyM,
        'captured_at': capture.capturedAt.toUtc().toIso8601String(),
      });
    final response = await http.Response.fromStream(await client.send(request));
    if (response.bodyBytes.length > 4096) throw StateError('Attendance not confirmed');
    final data = jsonDecode(response.body);
    if (response.statusCode != 201 || data is! Map<String, dynamic> ||
        data['action'] != (clockIn ? 'clock_in' : 'clock_out') ||
        data['branch_id'] != branchId ||
        data['session_id'] is! int || (data['session_id'] as int) <= 0 ||
        data['event_id'] is! int || (data['event_id'] as int) <= 0) {
      if (data is Map && data['code'] == 'OUTSIDE_PERIMETER') {
        throw StateError('You are outside the authorized office perimeter.');
      }
      throw StateError('Attendance was not confirmed. Refresh status before retrying.');
    }
  }

  @override
  Future<StaffMonitorReceipt> submitObservation(
      StaffAttendanceSession session, StaffLocationCapture capture) async {
    final csrf = csrfToken?.call();
    final age = DateTime.now().difference(capture.capturedAt);
    if (csrf == null || csrf.isEmpty || session.id <= 0 ||
        session.clockedOutAt != null ||
        !RegExp(r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$').hasMatch(session.branchId) ||
        !capture.latitude.isFinite || capture.latitude.abs() > 90 ||
        !capture.longitude.isFinite || capture.longitude.abs() > 180 ||
        !capture.accuracyM.isFinite || capture.accuracyM <= 0 ||
        age < const Duration(seconds: -5) || age > const Duration(seconds: 30)) {
      throw StateError('Active session and fresh location required');
    }
    final request = http.Request('POST', _url('/api/v1/staff/attendance/monitor'))
      ..followRedirects = false
      ..headers.addAll({
        'Content-Type': 'application/json', 'Accept': 'application/json',
        'Cache-Control': 'no-store', 'x-csrf-token': csrf,
        if (!browserManagedOrigin) 'Origin': origin.toString(),
      })
      ..body = jsonEncode({
        'session_id': session.id, 'branch_id': session.branchId,
        'latitude': capture.latitude, 'longitude': capture.longitude,
        'accuracy_m': capture.accuracyM,
        'captured_at': capture.capturedAt.toUtc().toIso8601String(),
      });
    final response = await http.Response.fromStream(await client.send(request));
    if (response.statusCode != 200 || response.bodyBytes.length > 4096) {
      throw StateError('Monitoring observation not confirmed');
    }
    final data = jsonDecode(response.body);
    if (data is! Map<String, dynamic> || data['session_id'] is! int ||
        data['session_id'] != session.id || data['observed_at'] is! String ||
        data['transition_recorded'] is! bool) {
      throw const FormatException('Invalid monitoring response');
    }
    StaffPerimeterReading parse(Object? value) {
      switch (value) {
        case 'verified_inside': return StaffPerimeterReading.inside;
        case 'verified_outside': return StaffPerimeterReading.outside;
        case 'unverified': return StaffPerimeterReading.unverified;
        default: throw const FormatException('Invalid perimeter state');
      }
    }
    final reading = parse(data['reading']);
    final confirmed = parse(data['last_confirmed']);
    final observed = DateTime.parse(data['observed_at'] as String);
    final transition = data['transition_recorded'] as bool;
    if (!observed.isUtc || confirmed == StaffPerimeterReading.unverified ||
        (transition && reading != confirmed)) {
      throw const FormatException('Inconsistent monitoring response');
    }
    return StaffMonitorReceipt(session.id, reading, confirmed, observed, transition);
  }

  @override
  Future<OwnerPunctualityPage> punctuality(String workDate, {String? after, int limit = 50}) async {
    if (!_rosterDate(workDate) || limit < 1 || limit > 100 ||
        (after != null && !_rosterUuid(after))) throw ArgumentError('Invalid report query');
    final request = http.Request('GET', _url('/api/v1/staff/manage/attendance/punctuality')
        .replace(queryParameters: {'work_date': workDate, 'limit': '$limit',
          if (after != null) 'after': after}))
      ..followRedirects = false
      ..headers.addAll({'Accept': 'application/json', 'Cache-Control': 'no-store'});
    final response = await http.Response.fromStream(await client.send(request));
    if (response.statusCode != 200 || response.bodyBytes.length > 262144) {
      throw StateError('Punctuality report unavailable');
    }
    final data = jsonDecode(response.body);
    if (data is! Map<String, dynamic> || data['work_date'] != workDate ||
        data['rows'] is! List || !data.containsKey('next_after')) {
      throw const FormatException('Invalid punctuality report');
    }
    final raw = data['rows'] as List;
    if (raw.length > limit) throw const FormatException('Oversized report');
    final rows = <OwnerPunctualityRow>[];
    final seen = <String>{};
    for (final row in raw) {
      if (row is! Map<String, dynamic>) throw const FormatException('Invalid report row');
      final id = row['employee_id'], status = row['status'], name = row['employee_name'];
      if (id is! String || !_rosterUuid(id) || !seen.add(id) ||
          status is! String || !const {'on_time', 'late', 'not_started',
            'pending_clock_in', 'no_recorded_clock_in', 'not_scheduled', 'unknown'}.contains(status) ||
          (name != null && (name is! String || name.length > 200))) {
        throw const FormatException('Invalid punctuality fields');
      }
      DateTime? timestamp(String key) {
        final v = row[key];
        if (v == null) return null;
        if (v is! String) throw const FormatException('Invalid timestamp');
        final parsed = DateTime.parse(v);
        if (!parsed.isUtc) throw const FormatException('Missing timestamp offset');
        return parsed;
      }
      int? number(String key) {
        final v = row[key];
        if (v == null) return null;
        if (v is! int || v < 0) throw const FormatException('Invalid report number');
        return v;
      }
      final grace = number('grace_minutes');
      if (grace != null && grace > 120) throw const FormatException('Invalid grace');
      final start = timestamp('starts_at'), end = timestamp('ends_at');
      final first = timestamp('first_clock_in'), cutoff = timestamp('as_of');
      final seconds = number('seconds_after_scheduled_start');
      if (cutoff == null || ((status == 'late' || status == 'on_time') &&
          (start == null || end == null || first == null || seconds == null || grace == null))) {
        throw const FormatException('Incomplete report row');
      }
      rows.add(OwnerPunctualityRow(id, status, name as String?, start, end, first, grace, seconds));
    }
    final cursor = data['next_after'];
    if (cursor != null && (cursor is! String || !_rosterUuid(cursor) ||
        rows.length != limit || cursor != rows.last.employeeId || cursor == after)) {
      throw const FormatException('Invalid report cursor');
    }
    return OwnerPunctualityPage(List.unmodifiable(rows), cursor as String?);
  }

  @override
  Future<OwnerMonthlyPunctualityPage> monthlyPunctuality(String month, {String? after, int limit = 50}) async {
    if (!_rosterDate(month) || !month.endsWith('-01') || limit < 1 || limit > 100 ||
        (after != null && !_rosterUuid(after))) {
      throw ArgumentError('Invalid monthly punctuality query');
    }
    final request = http.Request('GET', _url('/api/v1/staff/manage/attendance/monthly-punctuality')
        .replace(queryParameters: {'month': month, 'limit': '$limit',
          if (after != null) 'after': after}))
      ..followRedirects = false
      ..headers.addAll({'Accept': 'application/json', 'Cache-Control': 'no-store'});
    final response = await http.Response.fromStream(await client.send(request));
    if (response.statusCode != 200 || response.bodyBytes.length > 262144) {
      throw StateError('Monthly punctuality report unavailable');
    }
    final data = jsonDecode(response.body);
    if (data is! Map<String, dynamic> || data['month'] != month ||
        data['timezone'] != 'Africa/Maseru' || data['rows'] is! List ||
        !data.containsKey('next_after')) throw const FormatException('Invalid monthly punctuality report');
    final raw = data['rows'] as List;
    if (raw.length > limit) throw const FormatException('Oversized monthly punctuality report');
    final rows = <OwnerMonthlyPunctualityRow>[];
    var previous = after;
    for (final row in raw) {
      if (row is! Map<String, dynamic>) throw const FormatException('Invalid employee report');
      final id = row['employee_id'], name = row['employee_name'];
      if (id is! String || !_rosterUuid(id) ||
          (previous != null && id.compareTo(previous) <= 0) ||
          (name != null && (name is! String || name.length > 200))) {
        throw const FormatException('Invalid employee fields');
      }
      previous = id;
      final counts = <String, int>{};
      for (final key in const ['roster_days', 'scheduled_days', 'on_time', 'late',
          'not_started', 'pending_clock_in', 'no_recorded_clock_in', 'unknown',
          'not_scheduled', 'total_late_seconds']) {
        final value = row[key];
        if (value is! int || value < 0) throw const FormatException('Invalid punctuality count');
        counts[key] = value;
      }
      final scheduled = counts['scheduled_days']!;
      final roster = counts['roster_days']!;
      final classified = ['on_time', 'late', 'not_started', 'pending_clock_in',
        'no_recorded_clock_in', 'unknown'].fold<int>(0, (sum, key) => sum + counts[key]!);
      if (roster > 31 || scheduled != classified ||
          roster != scheduled + counts['not_scheduled']! ||
          (counts['late'] == 0 && counts['total_late_seconds'] != 0)) {
        throw const FormatException('Inconsistent monthly punctuality counts');
      }
      rows.add(OwnerMonthlyPunctualityRow(id, name as String?, Map.unmodifiable(counts)));
    }
    final cursor = data['next_after'];
    if (cursor != null && (cursor is! String || !_rosterUuid(cursor) ||
        rows.length != limit || cursor != rows.last.employeeId)) {
      throw const FormatException('Invalid monthly punctuality cursor');
    }
    return OwnerMonthlyPunctualityPage(List.unmodifiable(rows), cursor as String?);
  }

  @override
  Future<List<int>> monthlyExport(String month, String format) async {
    if (!_rosterDate(month) || !month.endsWith('-01') ||
        !const ['pdf', 'xlsx'].contains(format)) {
      throw ArgumentError('Invalid monthly export query');
    }
    final mime = format == 'pdf' ? 'application/pdf'
        : 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';
    final request = http.Request('GET', _url('/api/v1/staff/manage/attendance/monthly-export')
        .replace(queryParameters: {'month': month, 'format': format}))
      ..followRedirects = false
      ..headers.addAll({'Accept': mime, 'Cache-Control': 'no-store'});
    final response = await client.send(request);
    const maxBytes = 16 * 1024 * 1024;
    if (response.statusCode != 200 ||
        response.headers['content-type']?.split(';').first.trim() != mime ||
        (response.contentLength ?? 0) > maxBytes) {
      final subscription = response.stream.listen((_) {});
      await subscription.cancel();
      throw StateError('Monthly export unavailable');
    }
    final bytes = <int>[];
    await for (final chunk in response.stream) {
      if (bytes.length + chunk.length > maxBytes) {
        throw StateError('Monthly export too large');
      }
      bytes.addAll(chunk);
    }
    final signature = format == 'pdf' ? const [37, 80, 68, 70, 45] : const [80, 75, 3, 4];
    if (bytes.length < signature.length ||
        !List.generate(signature.length, (i) => bytes[i] == signature[i]).every((v) => v)) {
      throw const FormatException('Invalid monthly export');
    }
    return bytes;
  }

  @override
  Future<OwnerMonthlyAttendancePage> monthlyAttendance(String month, {String? after, int limit = 50}) async {
    if (!_rosterDate(month) || !month.endsWith('-01') || limit < 1 || limit > 100 ||
        (after != null && !_rosterUuid(after))) {
      throw ArgumentError('Invalid monthly report query');
    }
    final request = http.Request('GET', _url('/api/v1/staff/manage/attendance/monthly-summary')
        .replace(queryParameters: {'month': month, 'limit': '$limit',
          if (after != null) 'after': after}))
      ..followRedirects = false
      ..headers.addAll({'Accept': 'application/json', 'Cache-Control': 'no-store'});
    final response = await http.Response.fromStream(await client.send(request));
    if (response.statusCode != 200 || response.bodyBytes.length > 262144) {
      throw StateError('Monthly attendance report unavailable');
    }
    final data = jsonDecode(response.body);
    if (data is! Map<String, dynamic> || data['month'] != month ||
        data['timezone'] != 'Africa/Maseru' || data['rows'] is! List ||
        !data.containsKey('next_after')) throw const FormatException('Invalid monthly report');
    final raw = data['rows'] as List;
    if (raw.length > limit) throw const FormatException('Oversized monthly report');
    final rows = <OwnerMonthlyAttendanceRow>[];
    final seen = <String>{};
    var previous = after;
    for (final row in raw) {
      if (row is! Map<String, dynamic>) throw const FormatException('Invalid employee report');
      final id = row['employee_id'], name = row['employee_name'];
      if (id is! String || !_rosterUuid(id) || !seen.add(id) ||
          (previous != null && id.compareTo(previous) <= 0) ||
          (name != null && (name is! String || name.length > 200))) {
        throw const FormatException('Invalid employee fields');
      }
      previous = id;
      int count(String key) {
        final v = row[key];
        if (v is! int || v < 0) throw const FormatException('Invalid monthly count');
        return v;
      }
      rows.add(OwnerMonthlyAttendanceRow(id, name as String?, count('branches_with_records'),
          count('open_sessions'), count('closed_sessions'), count('recorded_seconds')));
    }
    final cursor = data['next_after'];
    if (cursor != null && (cursor is! String || !_rosterUuid(cursor) ||
        rows.length != limit || cursor != rows.last.employeeId)) {
      throw const FormatException('Invalid monthly cursor');
    }
    return OwnerMonthlyAttendancePage(List.unmodifiable(rows), cursor as String?);
  }

  @override
  Future<List<OwnerDailyAttendanceBranch>> dailyAttendanceSummary(String workDate) async {
    if (!_rosterDate(workDate)) throw ArgumentError('Invalid report date');
    final request = http.Request('GET',
        _url('/api/v1/staff/manage/attendance/daily-summary')
            .replace(queryParameters: {'work_date': workDate}))
      ..followRedirects = false
      ..headers.addAll({'Accept': 'application/json', 'Cache-Control': 'no-store'});
    final response = await http.Response.fromStream(await client.send(request));
    if (response.statusCode != 200 || response.bodyBytes.length > 131072) {
      throw StateError('Attendance report unavailable or access denied');
    }
    final data = jsonDecode(response.body);
    if (data is! Map<String, dynamic> || data['work_date'] != workDate ||
        data['timezone'] != 'Africa/Maseru' || data['branches'] is! List) {
      throw const FormatException('Invalid attendance report');
    }
    final seen = <String>{};
    final result = <OwnerDailyAttendanceBranch>[];
    for (final row in data['branches'] as List) {
      if (row is! Map<String, dynamic>) {
        throw const FormatException('Invalid attendance branch');
      }
      final id = row['branch_id'];
      if (id is! String || !_rosterUuid(id) || !seen.add(id)) {
        throw const FormatException('Invalid or duplicate attendance branch');
      }
      int count(String key) {
        final value = row[key];
        if (value is! int || value < 0) {
          throw const FormatException('Invalid attendance count');
        }
        return value;
      }
      final name = row['branch_name'];
      if (name != null && (name is! String || name.trim().isEmpty || name.length > 120)) {
        throw const FormatException('Invalid attendance branch name');
      }
      result.add(OwnerDailyAttendanceBranch(id, count('employees_with_records'),
          count('open_sessions'), count('closed_sessions'), count('recorded_seconds'),
          branchName: name as String?));
    }
    return List.unmodifiable(result);
  }

  @override
  Future<OwnerAttendanceAlertPage> attendanceAlerts({int after = 0, int limit = 50}) async {
    if (after < 0 || limit < 1 || limit > 100) {
      throw ArgumentError('Invalid alert pagination');
    }
    final uri = _url('/api/v1/staff/manage/attendance/alerts').replace(
        queryParameters: {'after': '$after', 'limit': '$limit'});
    final request = http.Request('GET', uri)
      ..followRedirects = false
      ..headers.addAll({'Accept': 'application/json', 'Cache-Control': 'no-store'});
    final response = await http.Response.fromStream(await client.send(request));
    if (response.statusCode != 200 || response.bodyBytes.length > 65536) {
      throw StateError('Owner attendance inbox unavailable');
    }
    final data = jsonDecode(response.body);
    if (data is! Map<String, dynamic> || data['alerts'] is! List ||
        data['next_after'] is! int || data['has_more'] is! bool) {
      throw const FormatException('Invalid alert page');
    }
    final rows = data['alerts'] as List;
    if (rows.length > limit) throw const FormatException('Oversized alert page');
    final alerts = <OwnerAttendanceAlert>[];
    var previous = after;
    for (final row in rows) {
      if (row is! Map<String, dynamic>) throw const FormatException('Invalid alert');
      final id = row['alert_id'];
      final session = row['session_id'];
      final employee = row['employee_id'];
      final branch = row['branch_id'];
      final event = row['event_type'];
      final observed = row['observed_at'];
      if (id is! int || id <= previous || session is! int || session <= 0 ||
          employee is! String || employee.isEmpty || employee.length > 36 ||
          branch is! String || branch.isEmpty || branch.length > 36 ||
          event is! String ||
          !['reported_outside_perimeter', 'reported_inside_perimeter'].contains(event) ||
          observed is! String) {
        throw const FormatException('Invalid attendance alert');
      }
      final date = DateTime.parse(observed);
      if (!date.isUtc) throw const FormatException('Invalid alert timestamp');
      String? label(Object? value, int maxLength) {
        if (value == null) return null;
        if (value is! String || value.length > maxLength) {
          throw const FormatException('Invalid attendance label');
        }
        final trimmed = value.trim();
        return trimmed.isEmpty ? null : trimmed;
      }
      alerts.add(OwnerAttendanceAlert(id, session, employee, branch, event, date,
          employeeName: label(row['employee_name'], 200),
          branchName: label(row['branch_name'], 120)));
      previous = id;
    }
    if (data['next_after'] != previous ||
        (data['has_more'] == true && rows.length != limit)) {
      throw const FormatException('Invalid alert cursor');
    }
    return OwnerAttendanceAlertPage(List.unmodifiable(alerts), previous, data['has_more'] as bool);
  }

  @override
  Future<OwnerAccessEventPage> accessEvents({OwnerAccessCursor? before, int limit = 50}) async {
    final uuid = RegExp(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$');
    bool validId(Object? value) => value is String && uuid.hasMatch(value);
    if (limit < 1 || limit > 100 ||
        (before != null && (!validId(before.eventId) ||
          DateTime.tryParse(before.observedAt)?.isUtc != true))) {
      throw ArgumentError('Invalid access event pagination');
    }
    final uri = _url('/api/v1/staff/manage/attendance/access-events').replace(
      queryParameters: {'limit': '$limit',
        if (before != null) 'before_at': before.observedAt,
        if (before != null) 'before_id': before.eventId});
    final request = http.Request('GET', uri)
      ..followRedirects = false
      ..headers.addAll({'Accept': 'application/json', 'Cache-Control': 'no-store'});
    final response = await http.Response.fromStream(await client.send(request));
    if (response.statusCode != 200 || response.bodyBytes.length > 131072) {
      throw StateError('Owner access inbox unavailable');
    }
    final data = jsonDecode(response.body);
    if (data is! Map<String, dynamic> || data['events'] is! List ||
        data['has_more'] is! bool) {
      throw const FormatException('Invalid access page');
    }
    final rows = data['events'] as List;
    if (rows.length > limit) throw const FormatException('Oversized access page');
    final events = <OwnerAccessEvent>[];
    final seen = <String>{};
    DateTime? previous = before == null ? null : DateTime.parse(before.observedAt);
    String? previousId = before?.eventId;
    String? lastRaw;
    String? label(Object? value, int maxLength) {
      if (value == null) return null;
      if (value is! String || value.length > maxLength) {
        throw const FormatException('Invalid access event label');
      }
      return value.trim().isEmpty ? null : value.trim();
    }
    for (final row in rows) {
      if (row is! Map<String, dynamic>) throw const FormatException('Invalid access event');
      final id = row['event_id'];
      final employee = row['employee_id'];
      final branch = row['branch_id'];
      final kind = row['event_type'];
      final observed = row['observed_at'];
      if (!validId(id) || !validId(employee) ||
          (branch != null && !validId(branch)) ||
          !['reported_login_outside', 'staff_logged_out'].contains(kind) ||
          (kind == 'reported_login_outside' && branch == null) ||
          observed is! String) {
        throw const FormatException('Invalid access event fields');
      }
      final date = DateTime.parse(observed);
      final eventId = id as String;
      if (!date.isUtc || !seen.add(eventId) ||
          (previous != null && (date.isAfter(previous) ||
            (date == previous && eventId.compareTo(previousId!) >= 0)))) {
        throw const FormatException('Invalid access event ordering');
      }
      events.add(OwnerAccessEvent(eventId, employee as String, kind as String,
          date, branchId: branch as String?,
          employeeName: label(row['employee_name'], 200),
          branchName: label(row['branch_name'], 120)));
      previous = date;
      previousId = eventId;
      lastRaw = observed;
    }
    final cursor = data['next_before'];
    OwnerAccessCursor? next;
    if (data['has_more'] == true) {
      if (rows.length != limit || cursor is! Map<String, dynamic> ||
          cursor['event_id'] != previousId || cursor['observed_at'] != lastRaw) {
        throw const FormatException('Invalid access page cursor');
      }
      next = OwnerAccessCursor(lastRaw!, previousId!);
    } else if (cursor != null) {
      throw const FormatException('Unexpected access page cursor');
    }
    return OwnerAccessEventPage(List.unmodifiable(events), next);
  }


  @override
  Future<List<OwnerRosterEmployee>> rosterEmployees() async {
    final request = http.Request('GET',
        _url('/api/v1/staff/manage/attendance/work-roster/employees'))
      ..followRedirects = false
      ..headers.addAll({'Accept': 'application/json', 'Cache-Control': 'no-store'});
    final response = await http.Response.fromStream(await client.send(request));
    if (response.statusCode != 200 || response.bodyBytes.length > 131072) {
      throw StateError('Roster employee directory unavailable or access denied');
    }
    final data = jsonDecode(response.body);
    if (data is! Map<String, dynamic> || data['employees'] is! List) {
      throw const FormatException('Invalid roster employee directory');
    }
    final raw = data['employees'] as List;
    if (raw.length >= 100) {
      throw const FormatException('Incomplete roster employee directory');
    }
    final employees = <OwnerRosterEmployee>[];
    String? previous;
    for (final row in raw) {
      if (row is! Map<String, dynamic> || !_rosterUuid(row['employee_id']) ||
          !const {'COMPANY_OWNER', 'COMPANY_ADMIN', 'BRANCH_MANAGER',
            'LOAN_OFFICER', 'CREDIT_ANALYST'}.contains(row['role']) ||
          !row.containsKey('name')) {
        throw const FormatException('Invalid roster employee');
      }
      final id = row['employee_id'] as String;
      final name = row['name'];
      if ((previous != null && id.compareTo(previous) <= 0) ||
          (name != null && (name is! String || name.length > 200 || name.trim().isEmpty))) {
        throw const FormatException('Invalid roster employee identity or name');
      }
      employees.add(OwnerRosterEmployee(id, row['role'] as String, name as String?));
      previous = id;
    }
    return List.unmodifiable(employees);
  }


  @override
  Future<StaffNotificationPage> attendanceNotifications(
      {StaffNotificationCursor? before, int limit = 50}) async {
    bool validKey(Object? value) => value is String && value.isNotEmpty &&
        value.length <= 200 && RegExp(r'^[a-z0-9:-]+$').hasMatch(value);
    if (limit < 1 || limit > 100 || (before != null &&
        (!validKey(before.key) || DateTime.tryParse(before.createdAt)?.isUtc != true))) {
      throw ArgumentError('Invalid notification cursor');
    }
    final request = http.Request('GET', _url('/api/v1/staff/attendance/notifications')
      .replace(queryParameters: {'limit': '$limit',
        if (before != null) 'before_at': before.createdAt,
        if (before != null) 'before_key': before.key}))
      ..followRedirects = false
      ..headers.addAll({'Accept': 'application/json', 'Cache-Control': 'no-store'});
    final response = await http.Response.fromStream(await client.send(request));
    if (response.statusCode != 200 || response.bodyBytes.length > 131072) {
      throw StateError('Attendance inbox unavailable or access denied');
    }
    final data = jsonDecode(response.body);
    if (data is! Map<String, dynamic> || data['notifications'] is! List ||
        !data.containsKey('next_before')) {
      throw const FormatException('Invalid notification page');
    }
    final rows = data['notifications'] as List;
    if (rows.length > limit) throw const FormatException('Oversized notification page');
    DateTime timestamp(Object? value) {
      if (value is! String) throw const FormatException('Invalid notification timestamp');
      final parsed = DateTime.parse(value);
      if (!parsed.isUtc) throw const FormatException('Unverified notification timezone');
      return parsed;
    }
    final notifications = <StaffAttendanceNotification>[];
    final seen = <String>{};
    DateTime? previous = before == null ? null : timestamp(before.createdAt);
    String? previousKey = before?.key;
    String? lastRaw;
    for (final row in rows) {
      if (row is! Map<String, dynamic> || !validKey(row['key']) ||
          !_rosterUuid(row['employee_id']) ||
          !const {'morning_reminder', 'reported_outside_perimeter',
            'reported_inside_perimeter', 'reported_login_outside',
            'staff_logged_out'}.contains(row['event_type']) ||
          !row.containsKey('expires_at') || !row.containsKey('read_at')) {
        throw const FormatException('Invalid notification fields');
      }
      final key = row['key'] as String;
      final kind = row['event_type'] as String;
      final employee = row['employee_id'] as String;
      final observed = timestamp(row['observed_at']);
      final created = timestamp(row['created_at']);
      final expiry = row['expires_at'] == null ? null : timestamp(row['expires_at']);
      final read = row['read_at'] == null ? null : timestamp(row['read_at']);
      if (!seen.add(key) || observed.isAfter(created) ||
          ((kind == 'morning_reminder') != (expiry != null)) ||
          (expiry != null && !expiry.isAfter(observed)) ||
          (read != null && read.isBefore(created)) ||
          (previous != null && (created.isAfter(previous) ||
            (created == previous && key.compareTo(previousKey!) >= 0)))) {
        throw const FormatException('Invalid notification sequence');
      }
      notifications.add(StaffAttendanceNotification(key, employee, kind,
          observed, created, expiry, read));
      previous = created;
      previousKey = key;
      lastRaw = row['created_at'] as String;
    }
    final cursor = data['next_before'];
    StaffNotificationCursor? next;
    if (cursor != null) {
      if (rows.length != limit || cursor is! Map<String, dynamic> ||
          cursor['created_at'] != lastRaw || cursor['key'] != previousKey) {
        throw const FormatException('Invalid notification page cursor');
      }
      next = StaffNotificationCursor(lastRaw!, previousKey!);
    }
    return StaffNotificationPage(List.unmodifiable(notifications), next);
  }

  static bool _rosterUuid(Object? value) => value is String &&
      RegExp(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$').hasMatch(value);

  static bool _rosterDate(String value) {
    if (!RegExp(r'^\d{4}-\d{2}-\d{2}$').hasMatch(value)) return false;
    final date = DateTime.tryParse(value);
    return date != null && date.year > 0 &&
        date.toIso8601String().substring(0, 10) == value;
  }

  @override
  Future<OwnerWorkRosterPage> workRoster(String workDate, {String? after, int limit = 50}) async {
    if (!_rosterDate(workDate) || limit < 1 || limit > 100 ||
        (after != null && !_rosterUuid(after))) {
      throw ArgumentError('Invalid roster query');
    }
    final request = http.Request('GET', _url('/api/v1/staff/manage/attendance/work-roster')
        .replace(queryParameters: {'work_date': workDate, 'limit': '$limit',
          if (after != null) 'after': after}))
      ..followRedirects = false
      ..headers.addAll({'Accept': 'application/json', 'Cache-Control': 'no-store'});
    final response = await http.Response.fromStream(await client.send(request));
    if (response.statusCode != 200 || response.bodyBytes.length > 131072) {
      throw StateError('Work roster unavailable or access denied');
    }
    final data = jsonDecode(response.body);
    if (data is! Map<String, dynamic> || data['rows'] is! List ||
        !data.containsKey('next_after')) {
      throw const FormatException('Invalid work roster page');
    }
    final raw = data['rows'] as List;
    if (raw.length > limit) throw const FormatException('Oversized roster page');
    final rows = <OwnerWorkRosterRow>[];
    String? previous = after;
    for (final row in raw) {
      if (row is! Map<String, dynamic> || !_rosterUuid(row['employee_id']) ||
          !_rosterUuid(row['recorded_by']) || row['scheduled_to_work'] is! bool ||
          row['recorded_at'] is! String) {
        throw const FormatException('Invalid roster row');
      }
      final employee = row['employee_id'] as String;
      final recorded = DateTime.parse(row['recorded_at'] as String);
      if (!recorded.isUtc || (previous != null && employee.compareTo(previous) <= 0)) {
        throw const FormatException('Invalid roster ordering or time');
      }
      rows.add(OwnerWorkRosterRow(employee, row['scheduled_to_work'] as bool,
          row['recorded_by'] as String, recorded));
      previous = employee;
    }
    final cursor = data['next_after'];
    if (cursor != null && (!_rosterUuid(cursor) || rows.length != limit || cursor != previous)) {
      throw const FormatException('Invalid roster cursor');
    }
    return OwnerWorkRosterPage(List.unmodifiable(rows), cursor as String?);
  }

  @override
  Future<bool> setWorkDay(String employeeId, String workDate, {required bool scheduledToWork}) async {
    if (!_rosterUuid(employeeId) || !_rosterDate(workDate)) {
      throw ArgumentError('Invalid employee or work date');
    }
    final csrf = csrfToken?.call();
    if (csrf == null || csrf.isEmpty) throw StateError('Secure owner action requires CSRF proof');
    final request = http.Request('POST', _url('/api/v1/staff/manage/attendance/work-roster'))
      ..followRedirects = false
      ..headers.addAll({'Accept': 'application/json', 'Content-Type': 'application/json',
        'Cache-Control': 'no-store', 'x-csrf-token': csrf,
        if (!browserManagedOrigin) 'Origin': origin.toString()})
      ..body = jsonEncode({'employee_id': employeeId, 'work_date': workDate,
        'scheduled_to_work': scheduledToWork});
    final response = await http.Response.fromStream(await client.send(request));
    if (response.statusCode != 200 || response.bodyBytes.length > 8192) {
      throw StateError('Roster update not confirmed');
    }
    final data = jsonDecode(response.body);
    if (data is! Map<String, dynamic> || data['employee_id'] != employeeId ||
        data['work_date'] != workDate || data['scheduled_to_work'] != scheduledToWork ||
        data['changed'] is! bool) {
      throw const FormatException('Invalid roster update receipt');
    }
    return data['changed'] as bool;
  }

  @override
  Future<OwnerWorkShiftPage> workShifts(String workDate, {String? after, int limit = 50}) async {
    if (!_rosterDate(workDate) || limit < 1 || limit > 100 ||
        (after != null && !_rosterUuid(after))) {
      throw ArgumentError('Invalid shift query');
    }
    final request = http.Request('GET', _url('/api/v1/staff/manage/attendance/work-shifts')
        .replace(queryParameters: {'work_date': workDate, 'limit': '$limit',
          if (after != null) 'after': after}))
      ..followRedirects = false
      ..headers.addAll({'Accept': 'application/json', 'Cache-Control': 'no-store'});
    final response = await http.Response.fromStream(await client.send(request));
    if (response.statusCode != 200 || response.bodyBytes.length > 131072) {
      throw StateError('Work shifts unavailable or access denied');
    }
    final data = jsonDecode(response.body);
    if (data is! Map<String, dynamic> || data['rows'] is! List ||
        !data.containsKey('next_after')) {
      throw const FormatException('Invalid work shift page');
    }
    final raw = data['rows'] as List;
    if (raw.length > limit) throw const FormatException('Oversized shift page');
    final seen = <String>{};
    final rows = <OwnerWorkShift>[];
    for (final row in raw) {
      if (row is! Map<String, dynamic>) throw const FormatException('Invalid shift');
      final id = row['employee_id'], start = row['starts_at'], end = row['ends_at'];
      final grace = row['grace_minutes'];
      if (id is! String || !_rosterUuid(id) || !seen.add(id) ||
          start is! String || end is! String || grace is! int || grace < 0 || grace > 120) {
        throw const FormatException('Invalid shift fields');
      }
      final startsAt = DateTime.parse(start), endsAt = DateTime.parse(end);
      if (!startsAt.isUtc || !endsAt.isUtc ||
          startsAt.add(const Duration(hours: 2)).toIso8601String().substring(0, 10) != workDate ||
          endsAt.difference(startsAt) <= Duration(minutes: grace) ||
          endsAt.difference(startsAt) > const Duration(hours: 24)) {
        throw const FormatException('Invalid shift interval');
      }
      rows.add(OwnerWorkShift(id, startsAt, endsAt, grace));
    }
    final cursor = data['next_after'];
    if (cursor != null && (cursor is! String || !_rosterUuid(cursor) ||
        rows.isEmpty || cursor != rows.last.employeeId || cursor == after)) {
      throw const FormatException('Invalid shift cursor');
    }
    return OwnerWorkShiftPage(List.unmodifiable(rows), cursor as String?);
  }

  @override
  Future<bool> setWorkShift(String employeeId, String workDate, {
    required DateTime startsAt, required DateTime endsAt, required int graceMinutes}) async {
    final start = startsAt.toUtc(), end = endsAt.toUtc();
    if (!_rosterUuid(employeeId) || !_rosterDate(workDate) ||
        start.add(const Duration(hours: 2)).toIso8601String().substring(0, 10) != workDate ||
        graceMinutes < 0 || graceMinutes > 120 ||
        end.difference(start) <= Duration(minutes: graceMinutes) ||
        end.difference(start) > const Duration(hours: 24)) {
      throw ArgumentError('Invalid shift settings');
    }
    final csrf = csrfToken?.call();
    if (csrf == null || csrf.isEmpty) throw StateError('Secure owner action requires CSRF proof');
    final request = http.Request('POST', _url('/api/v1/staff/manage/attendance/work-shifts'))
      ..followRedirects = false
      ..headers.addAll({'Accept': 'application/json', 'Content-Type': 'application/json',
        'Cache-Control': 'no-store', 'x-csrf-token': csrf,
        if (!browserManagedOrigin) 'Origin': origin.toString()})
      ..body = jsonEncode({'employee_id': employeeId, 'work_date': workDate,
        'starts_at': start.toIso8601String(), 'ends_at': end.toIso8601String(),
        'grace_minutes': graceMinutes});
    final response = await http.Response.fromStream(await client.send(request));
    if (response.statusCode != 200 || response.bodyBytes.length > 8192) {
      throw StateError('Shift update not confirmed');
    }
    final data = jsonDecode(response.body);
    if (data is! Map<String, dynamic> || data['employee_id'] != employeeId ||
        data['work_date'] != workDate || data['changed'] is! bool) {
      throw const FormatException('Invalid shift update receipt');
    }
    return data['changed'] as bool;
  }

  Future<List<Map<String, dynamic>>> _readOwnerList(
      String path, String key) async {
    final response = await client.get(_url(path),
      headers: {'Accept': 'application/json', 'Cache-Control': 'no-store'});
    if (response.statusCode != 200 || response.bodyBytes.length > 262144) {
      throw StateError('Owner staff directory unavailable or access denied');
    }
    final body = jsonDecode(response.body);
    if (body is! Map<String, dynamic> || body[key] is! List) {
      throw const FormatException('Invalid owner staff response');
    }
    final rows = body[key] as List;
    if (rows.length > 100 || rows.any((row) => row is! Map<String, dynamic>)) {
      throw const FormatException('Invalid owner staff list');
    }
    return List<Map<String, dynamic>>.unmodifiable(
      rows.cast<Map<String, dynamic>>());
  }

  @override
  Future<List<Map<String, dynamic>>> ownerBranches() =>
      _readOwnerList('/api/v1/staff/manage/branches', 'branches');

  @override
  Future<List<Map<String, dynamic>>> ownerStaff() =>
      _readOwnerList('/api/v1/staff/manage/members', 'members');

  @override
  Future<String> createStaffAccount(Map<String, dynamic> draft) async {
    final csrf = csrfToken?.call();
    if (csrf == null || csrf.isEmpty) {
      throw StateError('Secure owner action requires CSRF proof');
    }
    final response = await client.post(_url('/api/v1/staff/manage/members'),
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'Cache-Control': 'no-store',
        'x-csrf-token': csrf,
        if (!browserManagedOrigin) 'Origin': origin.toString(),
      },
      body: jsonEncode(draft),
    );
    if (response.statusCode == 503) {
      throw StateError('Staff account creation is not yet released.');
    }
    if (response.statusCode == 409) {
      throw StateError('Account already exists or the company staff limit is reached.');
    }
    if (response.statusCode != 201) {
      throw StateError('Staff registration was denied or needs owner verification.');
    }
    final data = jsonDecode(response.body);
    if (data is! Map<String, dynamic> ||
        data['created'] != true || data['staff_id'] is! String) {
      throw const FormatException('Staff registration not confirmed');
    }
    return data['staff_id'] as String;
  }

  @override
  Future<void> logout() async {
    final csrf = csrfToken?.call();
    // The server requires CSRF for every active session. If the cookie has
    // expired, let the same-origin server confirm logout and clear stale cookies.
    _invalidateSessionRequests();
    final res = await client.post(_url('/api/v1/staff/logout'),
        headers: {
          'Accept': 'application/json',
          'Cache-Control': 'no-store',
          if (csrf != null && csrf.isNotEmpty) 'x-csrf-token': csrf,
          if (!browserManagedOrigin) 'Origin': origin.toString(),
        });
    if (res.statusCode != 200) {
      throw StateError('Employee sign-out failed');
    }
    final body = jsonDecode(res.body);
    if (body is! Map<String, dynamic> || body['logged_out'] != true) {
      throw StateError('Employee sign-out was not confirmed');
    }
    _invalidateSessionRequests();
  }
}
