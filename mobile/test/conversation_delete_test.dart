import 'dart:convert';

import 'package:basalt_mobile/src/api.dart';
import 'package:basalt_mobile/src/conversations.dart';
import 'package:basalt_mobile/src/i18n.dart';
import 'package:basalt_mobile/src/settings.dart';
import 'package:basalt_mobile/src/voice.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'secret_fakes.dart';

void main() {
  /// Deletes the one conversation of the list and answers the question about its notes with [answer]; returns what was sent to the PC.
  Future<List<Object?>> run(WidgetTester tester, String answer) async {
    Texts.use('en');
    SharedPreferences.setMockInitialValues({'flutter.address': '100.64.1.2:7232', 'flutter.key': 'bsk_phone'});
    final sent = <Object?>[];
    final client = MockClient((r) async {
      if (r.url.path.endsWith('/delete')) {
        final body = jsonDecode(r.body) as Map;
        sent.add(body['notes']);
        if (body['notes'] == null) return http.Response(jsonEncode({'error': {'code': 'ask_notes', 'message': 'ask', 'notes': 3}}), 409);
        return http.Response(jsonEncode({'deleted': 's1'}), 200);
      }
      if (r.url.path == '/api/agent/sessions') {
        return http.Response(jsonEncode({'sessions': [{'id': 's1', 'title': 'Trip', 'state': 'idle', 'mode': 'default', 'workspace': '', 'chat': true, 'updated': 1}]}), 200);
      }
      return http.Response('{}', 200);
    });
    await http.runWithClient(() async {
      final settings = await AppSettings.load(secrets: FakeSecretStore());
      await tester.pumpWidget(MaterialApp(home: Scaffold(body: ConversationsPane(settings: settings, api: Api(settings), voice: Voice(settings), agent: false))));
      await tester.pump(const Duration(milliseconds: 300));
      await tester.longPress(find.text('Trip'));
      await tester.pump(const Duration(milliseconds: 400));
      await tester.tap(find.widgetWithText(FilledButton, Texts.t('conv.delete')));
      await tester.pump(const Duration(milliseconds: 400));
      await tester.pump(const Duration(milliseconds: 400));
      expect(find.text('Notes learned only from here: 3. Delete them too?'), findsOneWidget);
      await tester.tap(find.text(answer));
      await tester.pump(const Duration(milliseconds: 400));
      await tester.pumpWidget(const SizedBox());
      await tester.pump(const Duration(seconds: 1));
    }, () => client);
    return sent;
  }

  testWidgets('the notes stay when the person keeps them', (tester) async => expect(await run(tester, 'Keep the notes'), [null, false]));
  testWidgets('the notes go when the person says so', (tester) async => expect(await run(tester, 'Delete the notes too'), [null, true]));
  testWidgets('closing the question deletes nothing', (tester) async => expect(await run(tester, 'Cancel'), [null]));
}
