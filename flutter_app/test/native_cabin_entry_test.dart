import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:private_drive/native_cabin_entry.dart';
import 'package:private_drive/native_session.dart';
import 'package:private_drive/pilot_identity_api.dart';
import 'package:private_drive/pilot_identity_notice_page.dart';
import 'package:private_drive/pilot_cabin.dart';

void main() {
  setUp(() => SharedPreferences.setMockInitialValues({}));

  Future<void> tap(WidgetTester tester, String key) async {
    final finder = find.byKey(Key(key));
    if (finder.evaluate().isEmpty) {
      await tester.scrollUntilVisible(finder, 180,
        scrollable: find.byType(Scrollable).last);
    }
    await tester.ensureVisible(finder);
    await tester.tap(finder);
    await tester.pumpAndSettle();
  }
  Future<void> pumpEntry(WidgetTester tester, {String serverRole = 'passenger',
      bool phoneFirst = false, String approval = 'approved'}) async {
    final client = MockClient((request) async => http.Response('{"status":"$approval"}', 200));
    addTearDown(client.close);
    await tester.pumpWidget(MaterialApp(home: PdNativeCabinEntry(
      phoneFirst: phoneFirst,
      signInBuilder: (_, role, authenticated) => Scaffold(
        body: Column(children: [Text('Sign in $role', key: const Key('entry-test-sign-in')),
          FilledButton(key: const Key('entry-test-authenticate'),
            onPressed: () => authenticated(PdNativeSession(token: 'synthetic-token', userId: 'synthetic-id',
              role: serverRole, expiresAt: DateTime.now().add(const Duration(minutes: 1)))),
            child: const Text('Authenticate synthetic account')),
        ])),
      identityApiBuilder: (session) => PdIdentityApi(baseUrl: 'https://example.test',
        token: session.token, client: client),
    )));
    await tester.pumpAndSettle();
    addTearDown(() => tester.pumpWidget(const SizedBox.shrink()));
  }
  Future<void> skipPermissions(WidgetTester tester) async {
    final skip = find.byKey(const Key('permission-onboarding-skip'));
    if (skip.evaluate().isNotEmpty) await tap(tester, 'permission-onboarding-skip');
  }

  testWidgets('first screen shows passenger and pilot before phone or photo', (tester) async {
    await pumpEntry(tester);
    for (final role in ['passenger', 'pilot']) {
      expect(find.byKey(Key('entry-$role')), findsOneWidget);
    }
    expect(find.byKey(const Key('entry-dispatcher')), findsNothing);
    expect(find.byKey(const Key('entry-test-sign-in')), findsNothing);
    expect(find.byType(PdPilotIdentityNoticePage), findsNothing);
  });

  testWidgets('pilot opens photo first without granting pilot cabin access', (tester) async {
    await pumpEntry(tester);
    await tap(tester, 'entry-pilot');
    expect(find.byType(PdPilotIdentityNoticePage), findsOneWidget);
    expect(find.byType(PilotCabin), findsNothing);
    expect(find.byKey(const Key('entry-test-sign-in')), findsNothing);
    await tester.tap(find.byType(BackButton).first);
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('entry-cabin-selection')), findsOneWidget);
  });

  testWidgets('QA photo skip returns to selection without entering pilot cabin', (tester) async {
    await pumpEntry(tester);
    await tap(tester, 'entry-pilot');
    final skip = find.byKey(const Key('pilot-identity-notice-qa-skip'));
    if (const bool.fromEnvironment('PD_INTERNAL_QA')) {
      await tap(tester, 'pilot-identity-notice-qa-skip');
      expect(find.byKey(const Key('entry-cabin-selection')), findsOneWidget);
    } else {
      expect(skip, findsNothing);
    }
    expect(find.byType(PilotCabin), findsNothing);
  });

  testWidgets('passenger never sees photo and guest never receives staff rights', (tester) async {
    await pumpEntry(tester);
    await tap(tester, 'entry-passenger');
    if (!const bool.fromEnvironment('PD_INTERNAL_QA')) await tap(tester, 'entry-test-authenticate');
    await skipPermissions(tester);
    expect(find.byKey(const Key('passenger-entry-taxi')), findsOneWidget);
    expect(find.byType(PdPilotIdentityNoticePage), findsNothing);
    expect(find.byType(PilotCabin), findsNothing);
    expect(find.byKey(const Key('dispatcher-open-drawer')), findsNothing);
  });

  testWidgets('a dispatcher account does not unlock the native pilot cabin', (tester) async {
    await pumpEntry(tester, serverRole: 'dispatcher');
    await tap(tester, 'entry-pilot');
    await tap(tester, 'pilot-identity-notice-sign-in');
    await tap(tester, 'entry-test-authenticate');
    expect(find.byKey(const Key('entry-role-message')), findsOneWidget);
    expect(find.byType(PilotCabin), findsNothing);
    expect(find.byKey(const Key('entry-dispatcher')), findsNothing);
  });

  testWidgets('pilot cabin opens only after server-approved photo status', (tester) async {
    await pumpEntry(tester, serverRole: 'pilot');
    await tap(tester, 'entry-pilot');
    await tap(tester, 'pilot-identity-notice-sign-in');
    await tap(tester, 'entry-test-authenticate');
    expect(find.byType(PilotCabin), findsNothing);
    await tap(tester, 'pilot-identity-notice-acknowledge');
    await tap(tester, 'pilot-identity-notice-continue');
    expect(find.byType(PilotCabin), findsNothing);
    await tap(tester, 'pilot-identity-refresh');
    await skipPermissions(tester);
    expect(find.byType(PilotCabin), findsOneWidget);
  });

  testWidgets('QA44 pilot signs in first and existing approval skips the photo screen', (tester) async {
    await pumpEntry(tester, serverRole: 'pilot', phoneFirst: true);
    await tap(tester, 'entry-pilot');
    expect(find.byKey(const Key('entry-test-sign-in')), findsOneWidget);
    expect(find.byType(PdPilotIdentityNoticePage), findsNothing);
    await tap(tester, 'entry-test-authenticate');
    await skipPermissions(tester);
    expect(find.byType(PdPilotIdentityNoticePage), findsNothing);
    expect(find.byType(PilotCabin), findsOneWidget);
  });

  testWidgets('QA44 pilot without approval still needs the initial photo check', (tester) async {
    await pumpEntry(tester, serverRole: 'pilot', phoneFirst: true, approval: 'unverified');
    await tap(tester, 'entry-pilot');
    await tap(tester, 'entry-test-authenticate');
    expect(find.byType(PdPilotIdentityNoticePage), findsOneWidget);
    expect(find.byType(PilotCabin), findsNothing);
  });
}
