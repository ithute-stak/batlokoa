import 'dart:convert';
import 'dart:js_interop';
import 'dart:math';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'batlokoa_design.dart';
import 'batlokoa_logo.dart';

@JS('location.assign')
external void navigateToLogin(JSString url);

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
      request.headers.addAll({'Content-Type': 'application/json', 'X-CSRF-Token': csrf!});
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

  @override
  void initState() {
    super.initState();
    refresh();
  }

  Future<void> refresh({bool logout = false}) async {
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
            if (login)
              FilledButton(onPressed: () => navigateToLogin('/api/v1/auth/login'.toJS),
                  child: const Text('Sign in to Batlokoa'))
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
              if (current['applications'].isEmpty) const Text('No online applications yet.'),
              for (final row in current['applications'])
                Card(child: ListTile(
                  title: Text('${money(row["amount_minor"])} • ${row["months"]} months'),
                  subtitle: Text('${row["status"] == "draft" ? "Received for staff review" : row["status"]}\n${row["reference"]}'),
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
