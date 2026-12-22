import 'package:batlokoa/borrower_web.dart' as portal;
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  testWidgets('requires explicit consent and validates the branch code', (tester) async {
    await tester.pumpWidget(const MaterialApp(home: Scaffold(body: portal.ActivateAccount())));
    final button = find.widgetWithText(FilledButton, 'Continue to sign in');
    expect(tester.widget<FilledButton>(button).onPressed, isNull);
    await tester.tap(find.byType(Checkbox));
    await tester.pumpAndSettle();
    await tester.tap(button);
    await tester.pumpAndSettle();
    expect(find.text('Enter the 32 characters from your branch.'), findsOneWidget);
  });

  testWidgets('requires PDF, registered name, consent and final confirmation', (tester) async {
    tester.view.physicalSize = const Size(440, 1100);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final row = <String, dynamic>{
      'id': 'example', 'reference': 'TEST', 'number': 'DEMO-1',
      'version': 1, 'can_sign': true, 'status': 'awaiting_signatures',
    };
    var downloads = 0;
    var signatures = 0;
    Future<portal.RecordMap> request(String url, {portal.RecordMap? data, String? csrf}) async {
      expect(csrf, 'proof');
      if (url.endsWith('/sign')) {
        expect(data, {'id': 'example', 'version': 1, 'signature_name': 'Demo Customer',
          'consent': true, 'review_id': 'review'});
        signatures++;
        row.addAll({'version': 2, 'can_sign': false, 'status': 'borrower_signed'});
      }
      return {'agreement': row, 'review_id': 'review', 'pdf': 'sample'};
    }
    await tester.pumpWidget(MaterialApp(home: portal.AgreementPage(row, 'proof',
      request: request, save: (pdf, version) { downloads++; })));
    await tester.tap(find.text('Get latest agreement'));
    await tester.pumpAndSettle();
    expect(find.byType(TextField), findsNothing);
    await tester.tap(find.text('Download agreement PDF'));
    await tester.pumpAndSettle();
    expect(downloads, 1);
    await tester.enterText(find.byType(TextField), 'Demo Customer');
    await tester.pumpAndSettle();
    expect(tester.widget<FilledButton>(find.widgetWithText(FilledButton, 'Review signature')).onPressed, isNull);
    await tester.tap(find.byType(Checkbox));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Review signature'));
    await tester.pumpAndSettle();
    expect(signatures, 0);
    await tester.tap(find.text('Sign agreement'));
    await tester.pumpAndSettle();
    expect(signatures, 1);
    expect(find.text('Your electronic signature was recorded.'), findsOneWidget);
    expect(find.byType(Checkbox), findsNothing);
  });
}
