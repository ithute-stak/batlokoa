import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'batlokoa_design.dart';
import 'batlokoa_logo.dart';

import 'borrower_browser_stub.dart'
    if (dart.library.js_interop) 'borrower_browser_web.dart';

void main() => runApp(MaterialApp(
  title: 'Batlokoa • My loans',
  debugShowCheckedModeBanner: false,
  theme: BatlokoaDesign.theme(),
  home: const BorrowerHome(),
));

typedef RecordMap = Map<String, dynamic>;
const path = '/api/v1/me/portal';

String money(int value) =>
    'M ${value ~/ 100}.${(value % 100).toString().padLeft(2, '0')}';

String requestId() {
  final random = Random.secure();
  final digits = List.generate(32, (_) => random.nextInt(16).toRadixString(16));
  digits[12] = '4';
  digits[16] = (8 + random.nextInt(4)).toRadixString(16);
  return digits.join();
}

Future<RecordMap> gateway(String endpoint, {RecordMap? data, String? csrf}) async {
  if (Uri.base.scheme != 'https') throw 503;
  final client = http.Client();
  try {
    final request = http.Request(data == null ? 'GET' : 'POST', Uri.base.resolve(endpoint))
      ..followRedirects = false;
    if (data != null) {
      request.headers.addAll({'Content-Type': 'application/json', if (csrf != null) 'X-CSRF-Token': csrf});
      request.body = jsonEncode(data);
    }
    final result = await client.send(request).timeout(const Duration(seconds: 15));
    if (result.statusCode != 200) throw result.statusCode;
    return jsonDecode(await result.stream.bytesToString().timeout(const Duration(seconds: 10))) as RecordMap;
  } finally {
    client.close();
  }
}

class BorrowerHome extends StatefulWidget {
  const BorrowerHome({super.key});
  @override
  State<BorrowerHome> createState() => _BorrowerHomeState();
}

class _BorrowerHomeState extends State<BorrowerHome> {
  RecordMap? account;
  String? message;
  bool busy = true;
  bool login = false;
  Timer? expiry;

  @override
  void dispose() {
    expiry?.cancel();
    super.dispose();
  }

  void clearSessionView() {
    if (!mounted) return;
    setState(() {
      account = null;
      login = true;
    });
    Navigator.of(context).popUntil((route) => route.isFirst);
  }

  @override
  void initState() {
    super.initState();
    refresh();
  }

  Future<void> refresh({bool logout = false}) async {
    expiry?.cancel();
    final csrf = account?['csrf'];
    setState(() {
      busy = true;
      login = false;
      account = null;
      message = null;
    });
    try {
      if (logout) {
        await gateway('/api/v1/auth/logout', data: {}, csrf: csrf);
        login = true;
      } else {
        account = await gateway(path);
        if (mounted) {
          expiry = Timer(Duration(seconds: account!['expires_in']), clearSessionView);
        }
      }
    } catch (e) {
      login = e == 401;
      message = logout ? 'Sign-out could not be confirmed. Close this browser.'
          : e == 403 ? 'We could not verify your Batlokoa client account. Please contact your branch.'
          : 'Loan information is unavailable. Try again later.';
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final current = account;
    return Scaffold(
      appBar: AppBar(title: const Text('My loans'), actions: [
        if (current != null) ...[
          IconButton(tooltip: 'Refresh', icon: const Icon(Icons.refresh), onPressed: refresh),
          IconButton(tooltip: 'Sign out', icon: const Icon(Icons.logout),
              onPressed: () => refresh(logout: true)),
        ],
      ]),
      body: SafeArea(child: Center(child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 700),
        child: busy ? const CircularProgressIndicator() : ListView(
          padding: const EdgeInsets.all(20),
          children: [
            const Center(child: BatlokoaLogo(size: 80)),
            const SizedBox(height: 16),
            if (login) ...[
              Text('Your loan account', textAlign: TextAlign.center, style: Theme.of(context).textTheme.headlineSmall),
              const SizedBox(height: 12),
              const Text('Sign in with your linked account to track applications, check repayment dates and review agreements.', textAlign: TextAlign.center),
              const SizedBox(height: 20),
              FilledButton(onPressed: signIn, child: const Text('Sign in to Batlokoa')),
              const SizedBox(height: 12),
              OutlinedButton(onPressed: () => showDialog<void>(
                context: context, builder: (_) => const ActivateAccount()),
                child: const Text('Activate my account')),
              const SizedBox(height: 12),
              const Text('If you have not linked your account, contact your Batlokoa branch.', textAlign: TextAlign.center),
            ]
            else if (current == null) ...[
              Text(message ?? 'Please try again.'),
              TextButton(onPressed: refresh, child: const Text('Try again')),
            ] else ...[
              if (current['product'] != null)
                FilledButton.icon(icon: const Icon(Icons.add), label: const Text('Apply for a loan'),
                  onPressed: () async {
                    await Navigator.of(context).push(MaterialPageRoute<void>(
                      builder: (_) => ApplicationForm(current['product'], current['csrf'])));
                    if (mounted) await refresh();
                  }),
              const SizedBox(height: 20),
              Text('Balances and repayments', style: Theme.of(context).textTheme.titleLarge),
              if (current['loans'].isEmpty) const Text('No loans on this account.'),
              for (final loan in current['loans'])
                Card(child: ExpansionTile(
                  title: Text('${money(loan["balance_minor"])} outstanding'),
                  subtitle: Text('${loan["reference"]} • ${loan["status"]}'),
                  children: [
                    if (loan['schedule'].isEmpty) const ListTile(title: Text('No current instalments.')),
                    for (final item in loan['schedule'])
                      ListTile(
                        title: Text('#${item["number"]}  •  ${item["due"]}'),
                        subtitle: Text('Scheduled ${money(item["due_minor"])}\nPaid ${money(item["paid_minor"])} • ${item["status"].toString().replaceAll("_", " ")}'),
                      ),
                  ],
                )),
              const SizedBox(height: 20),
              Text('My applications', style: Theme.of(context).textTheme.titleLarge),
              if (current['applications'].isEmpty) const Text('No applications yet.'),
              for (final row in current['applications']) ApplicationProgress(row),
              const SizedBox(height: 20),
              Text('Loan agreements', style: Theme.of(context).textTheme.titleLarge),
              if (current['agreements'].isEmpty) const Text('No agreements available yet.'),
              for (final row in current['agreements'])
                Card(child: ListTile(
                  leading: const Icon(Icons.description_outlined),
                  title: Text(row['number']),
                  subtitle: Text(row['can_sign'] == true ? 'Ready to review and sign' : statusLabel(row['status'])),
                  trailing: const Icon(Icons.chevron_right),
                  onTap: () async {
                    await Navigator.of(context).push(MaterialPageRoute<void>(
                      builder: (_) => AgreementPage(row, current['csrf'])));
                    if (mounted) await refresh();
                  },
                )),
            ],
          ],
        ),
      ))),
    );
  }
}

class ApplicationForm extends StatefulWidget {
  const ApplicationForm(this.product, this.csrf, {super.key});
  final RecordMap product;
  final String csrf;
  @override
  State<ApplicationForm> createState() => _ApplicationFormState();
}

class _ApplicationFormState extends State<ApplicationForm> {
  final amount = TextEditingController();
  final months = TextEditingController();
  final purpose = TextEditingController();
  final id = requestId();
  DateTime? date;
  RecordMap? proposal;
  String? error;
  bool busy = false;
  bool uncertain = false;

  @override
  void dispose() {
    amount.dispose();
    months.dispose();
    purpose.dispose();
    super.dispose();
  }

  void review() {
    final p = widget.product;
    final parts = amount.text.trim().split('.');
    final valid = RegExp(r'^\d{1,10}(\.\d{1,2})?$').hasMatch(amount.text.trim());
    final cents = valid ? int.parse(parts.first) * 100 +
        (parts.length == 2 ? int.parse(parts.last.padRight(2, '0')) : 0) : 0;
    final term = int.tryParse(months.text.trim()) ?? 0;
    setState(() {
      if (!valid || cents <= 0 || cents < p['minimum'] || cents > p['maximum']) {
        error = 'Enter an amount within the product range, with up to two decimal places.';
      } else if (term < p['min_months'] || term > p['max_months']) {
        error = 'Check the repayment term.';
      } else if (date == null || purpose.text.trim().length < 3) {
        error = 'Choose a first payment date and describe the loan purpose.';
      } else {
        error = null;
        proposal = {'product_id': p['id'], 'request_id': id, 'amount_minor': cents,
          'months': term, 'purpose': purpose.text.trim(),
          'first_due': date!.toIso8601String().split('T').first};
      }
    });
  }

  Future<void> send() async {
    setState(() { busy = true; error = null; });
    try {
      final result = await gateway('$path/applications', data: proposal, csrf: widget.csrf);
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
        content: Text('Request received • ${result["application"]["reference"]}')));
      Navigator.of(context).pop();
    } catch (e) {
      if (!mounted) return;
      setState(() {
        busy = false;
        uncertain = uncertain || (e != 409 && e != 422 && e != 401 && e != 403);
        error = uncertain ? 'Receipt unconfirmed. Retry this same request or check My applications before starting another.'
          : e == 409 ? 'Please contact your branch about this request.'
          : e == 422 ? 'Check the product limits and proposed first payment date.'
          : 'Please return to My loans and sign in again.';
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = widget.product;
    final row = proposal;
    return PopScope(canPop: !busy, child: Scaffold(
      appBar: AppBar(title: const Text('Loan application')),
      body: SafeArea(child: Center(child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 560),
        child: ListView(padding: const EdgeInsets.all(20), children: [
          Text(p['name'], style: Theme.of(context).textTheme.titleLarge),
          const SizedBox(height: 18),
          if (row == null) ...[
            Text('${money(p["minimum"])} to ${money(p["maximum"])}'),
            TextField(controller: amount, keyboardType: const TextInputType.numberWithOptions(decimal: true),
              decoration: const InputDecoration(labelText: 'Amount (LSL)')),
            const SizedBox(height: 16),
            TextField(controller: months, keyboardType: TextInputType.number,
              decoration: InputDecoration(labelText: 'Months (${p["min_months"]}–${p["max_months"]})')),
            const SizedBox(height: 16),
            TextField(controller: purpose, maxLength: 500, maxLines: 2,
              decoration: const InputDecoration(labelText: 'What is the loan for?')),
            OutlinedButton(onPressed: () async {
              final now = DateTime.now();
              final chosen = await showDatePicker(context: context,
                firstDate: now.add(const Duration(days: 1)), lastDate: now.add(const Duration(days: 365)));
              if (mounted && chosen != null) setState(() => date = chosen);
            }, child: Text(date == null ? 'Choose first payment date' : date.toString().split(' ').first)),
          ] else ...[
            Text('${money(row["amount_minor"])} over ${row["months"]} months'),
            Text('Proposed first payment • ${row["first_due"]}'),
            Text(row['purpose']),
            const SizedBox(height: 16),
            const Text('Send this request only to Batlokoa for review. Rates, fees and final dates will be confirmed before you accept any offer.'),
            if (!uncertain) TextButton(onPressed: busy ? null : () => setState(() {
              proposal = null;
              error = null;
            }), child: const Text('Edit details')),
          ],
          if (error != null) Semantics(liveRegion: true, child: Text(error!,
              style: TextStyle(color: Theme.of(context).colorScheme.error))),
          const SizedBox(height: 16),
          FilledButton(onPressed: busy ? null : row == null ? review : send,
            child: Text(busy ? 'Sending…' : row == null ? 'Review application' : 'Send to Batlokoa')),
        ]),
      ))),
    ));
  }
}

String statusLabel(String value) => const {
  'draft': 'Received for staff review',
  'under_review': 'Under review',
  'borrower_signed': 'Waiting for company signature',
  'company_signed': 'Company signed',
  'awaiting_signatures': 'Awaiting signatures',
  'signed': 'Signed by both parties',
}[value] ?? value.replaceAll('_', ' ');

String day(String timestamp) => timestamp.split('T').first;

class ApplicationProgress extends StatelessWidget {
  const ApplicationProgress(this.row, {super.key});
  final RecordMap row;

  @override
  Widget build(BuildContext context) {
    const labels = {
      'created_at': 'Received', 'submitted_at': 'Submitted',
      'reviewed_at': 'Reviewed', 'approved_at': 'Approved', 'rejected_at': 'Declined',
    };
    return Card(child: ExpansionTile(
      title: Text('${money(row["amount_minor"])} • ${row["months"]} months'),
      subtitle: Text('${statusLabel(row["status"])}\n${row["reference"]}'),
      children: [
        for (final entry in labels.entries)
          if (row[entry.key] != null)
            ListTile(leading: const Icon(Icons.history), title: Text(entry.value),
              subtitle: Text(day(row[entry.key]))),
        if (row['approved_minor'] != null)
          ListTile(title: const Text('Approved amount'), subtitle: Text(money(row['approved_minor']))),
      ],
    ));
  }
}

class AgreementPage extends StatefulWidget {
  const AgreementPage(this.item, this.csrf, {super.key, this.request = gateway, this.save = saveCopy});
  final Future<RecordMap> Function(String, {RecordMap? data, String? csrf}) request;
  final void Function(String, int) save;
  final RecordMap item;
  final String csrf;
  @override
  State<AgreementPage> createState() => _AgreementPageState();
}

class _AgreementPageState extends State<AgreementPage> {
  final name = TextEditingController();
  RecordMap? review;
  String? error;
  bool busy = false;
  bool downloaded = false;
  bool consent = false;
  bool finished = false;

  @override
  void dispose() {
    name.dispose();
    super.dispose();
  }

  Future<void> fetchDocument() async {
    setState(() {
      busy = true;
      error = null;
      consent = downloaded = false;
      review = null;
      name.clear();
    });
    try {
      final data = await widget.request('$path/agreements/review',
        data: {'id': widget.item['id']}, csrf: widget.csrf);
      if (mounted) setState(() => review = data);
    } catch (e) {
      if (mounted) setState(() => error = e == 401 || e == 403
        ? 'Return to My loans and sign in again.'
        : 'The agreement is unavailable. Refresh your account or contact your branch.');
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  void download() {
    final data = review!;
    widget.save(data['pdf'], data['agreement']['version']);
    setState(() => downloaded = true);
  }

  Future<void> sign() async {
    final data = review!;
    final item = data['agreement'];
    final signer = name.text.trim();
    if (!consent || !downloaded || signer.length < 2 || busy) return;
    final confirmed = await showDialog<bool>(context: context, builder: (dialog) => AlertDialog(
      title: const Text('Confirm electronic signature'),
      content: Text('Sign ${item["number"]}, version ${item["version"]}, as $signer? Your signature will be recorded on this agreement.'),
      actions: [
        TextButton(onPressed: () => Navigator.pop(dialog, false), child: const Text('Cancel')),
        FilledButton(onPressed: () => Navigator.pop(dialog, true), child: const Text('Sign agreement')),
      ],
    ));
    if (confirmed != true || !mounted) return;
    setState(() { busy = true; error = null; });
    try {
      await widget.request('$path/agreements/sign', csrf: widget.csrf, data: {
        'id': item['id'], 'review_id': data['review_id'], 'version': item['version'],
        'consent': true, 'signature_name': signer,
      });
      if (!mounted) return;
      finished = true;
      await fetchDocument();
    } catch (e) {
      if (!mounted) return;
      setState(() {
        busy = false;
        error = e == 422 ? 'Use your full name as registered with Batlokoa.'
          : e == 409 ? 'This review expired or the agreement changed. Download the latest copy.'
          : e == 401 || e == 403 ? 'Return to My loans and sign in again.'
          : 'Signature unconfirmed. Check the latest copy before trying again.';
        if (e != 422) review = null;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final item = review?['agreement'] ?? widget.item;
    return PopScope(canPop: !busy, child: Scaffold(
      appBar: AppBar(title: const Text('Loan agreement')),
      body: SafeArea(child: Center(child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 580),
        child: ListView(padding: const EdgeInsets.all(20), children: [
          Text(item['number'], style: Theme.of(context).textTheme.titleLarge),
          Text('Loan ${item["reference"]} • Version ${item["version"]}'),
          const SizedBox(height: 12),
          Text(statusLabel(item['status'])),
          if (item['borrower_signed_at'] != null) Text('Your signature • ${day(item["borrower_signed_at"])}'),
          if (item['company_signed_at'] != null) Text('Company signature • ${day(item["company_signed_at"])}'),
          if (finished) const Text('Your electronic signature was recorded.'),
          const SizedBox(height: 20),
          if (busy) const LinearProgressIndicator()
          else if (review == null)
            FilledButton(onPressed: fetchDocument, child: const Text('Get latest agreement'))
          else ...[
            FilledButton.icon(onPressed: download, icon: const Icon(Icons.download),
              label: const Text('Download agreement PDF')),
            if (item['can_sign'] == true && !finished) ...[
              const SizedBox(height: 16),
              const Text('Read the full PDF before signing. Check the amount, fees and repayment dates. If anything is incorrect, contact your branch. This review expires in 10 minutes.'),
              if (downloaded) ...[
                const SizedBox(height: 18),
                TextField(controller: name, maxLength: 200, onChanged: (_) => setState(() {}),
                  decoration: const InputDecoration(labelText: 'Registered full name')),
                CheckboxListTile(contentPadding: EdgeInsets.zero, value: consent,
                  onChanged: (v) => setState(() => consent = v == true),
                  title: Text('I have read and accept agreement ${item["number"]}, version ${item["version"]}. I agree to sign electronically.')),
                FilledButton(onPressed: consent && name.text.trim().length >= 2 ? sign : null,
                  child: const Text('Review signature')),
              ],
            ],
          ],
          if (error != null) Semantics(liveRegion: true, child: Text(error!,
              style: TextStyle(color: Theme.of(context).colorScheme.error))),
        ]),
      ))),
    ));
  }
}

class ActivateAccount extends StatefulWidget {
  const ActivateAccount({super.key});

  @override
  State<ActivateAccount> createState() => _ActivateAccountState();
}

class _ActivateAccountState extends State<ActivateAccount> {
  final code = TextEditingController();
  bool consent = false;
  bool sending = false;
  String? error;

  @override
  void dispose() {
    code.dispose();
    super.dispose();
  }

  Future<void> submit() async {
    final value = code.text.trim().toLowerCase();
    if (!RegExp(r'^[0-9a-f]{32}$').hasMatch(value)) {
      setState(() => error = 'Enter the 32 characters from your branch.');
      return;
    }
    setState(() => sending = true);
    try {
      final response = await gateway('/api/v1/auth/activate',
          data: {'code': value, 'consent': consent});
      if (mounted) {
        code.clear();
        continueActivation(response['location'] as String);
      }
    } catch (_) {
      if (mounted) {
        setState(() {
          sending = false;
          error = 'Activation unavailable. Contact your branch for help.';
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    scrollable: true,
    title: const Text('Activate your account'),
    content: Column(mainAxisSize: MainAxisSize.min, children: [
      const Text('Use the code from your branch within 10 minutes. Sign in with the verified phone number on your Batlokoa record.'),
      TextField(controller: code, obscureText: true, enableSuggestions: false,
        autocorrect: false, maxLength: 32, enabled: !sending,
        decoration: InputDecoration(labelText: 'One-time code', errorText: error, errorMaxLines: 3)),
      CheckboxListTile(contentPadding: EdgeInsets.zero, value: consent,
        onChanged: sending ? null : (value) => setState(() => consent = value == true),
        title: const Text('I agree to link my sign-in identity to my Batlokoa loan account.')),
    ]),
    actions: [
      TextButton(onPressed: sending ? null : () => Navigator.pop(context), child: const Text('Cancel')),
      FilledButton(onPressed: consent && !sending ? submit : null, child: const Text('Continue to sign in')),
    ],
  );
}
