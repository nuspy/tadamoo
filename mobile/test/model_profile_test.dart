import 'dart:convert';

import 'package:basalt_mobile/src/api.dart';
import 'package:basalt_mobile/src/i18n.dart';
import 'package:basalt_mobile/src/model_profile_screen.dart';
import 'package:basalt_mobile/src/settings.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'secret_fakes.dart';

http.Response json(Object body, [int status = 200]) => http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json'});

/// A PC that lists two load profiles, answers `/health` and takes a load: the model in use changes after [loadsAfter] reads of `/health`.
class FakePc {
  FakePc({this.loadsAfter = 2, this.loadStatus = 200, this.loadBody});
  int loadsAfter;
  int loadStatus;
  Map<String, dynamic>? loadBody;
  String model = 'Qwen4-35B-A3B-heretic22-0.7';
  bool loaded = true;
  String? target;
  int reads = 0;
  final calls = <String>[];
  final bodies = <String, Map<String, dynamic>>{};

  final profiles = [
    {
      'name': 'Qwen4 DarrellBest · intell. 96,7 · senza censura · 545 t/s',
      'model': 'E:/Modelli/basalt/v2/Qwen/Qwen4-35B-A3B-darrellbest-0.7.basalt',
      'values': {'engine.max-context': 262144, 'engine.kv': 'int8', 'engine.ple-io': 'ram'},
      'voice': {'stt': {'on': true}},
      'default': false,
      'summary': {'text': '256K · int8 · spec 7', 'model_missing': false},
    },
    {
      'name': 'Muse pfrdn · intell. 97,5 · senza censura · 225 t/s',
      'model': 'E:/Modelli/basalt/v2/Muse/Muse-Glimmer-1.5-30B-NVFP4-Uncensored.basalt',
      'values': {'engine.max-context': 262144, 'engine.kv': 'int8'},
      'default': true,
      'summary': {'text': '256K · int8 · no MTP', 'model_missing': false},
    },
    {
      'name': 'Old one',
      'model': 'E:/Modelli/gone.basalt',
      'values': {},
      'default': false,
      'summary': {'text': '232K', 'model_missing': true},
    },
  ];

  Future<http.Response> handle(http.Request r) async {
    calls.add('${r.method} ${r.url.path}');
    if (r.body.isNotEmpty) bodies['${r.method} ${r.url.path}'] = jsonDecode(r.body) as Map<String, dynamic>;
    switch ('${r.method} ${r.url.path}') {
      case 'GET /health':
        if (target != null && ++reads >= loadsAfter) {
          model = target!;
          loaded = true;
          target = null;
        }
        return json({'status': 'ok', 'model': model, 'loaded': loaded, 'loading': !loaded});
      case 'GET /api/profiles':
        return json({'load': profiles});
      case 'POST /api/profiles':
        return json({'ok': true});
      case 'POST /api/loader/load':
        if (loadStatus != 200) return json(loadBody ?? {'error': {'message': 'busy'}}, loadStatus);
        final asked = (bodies['POST /api/loader/load']!['model'] as String).split('/').last.replaceAll('.basalt', '');
        target = asked;
        loaded = false;
        reads = 0;
        return json({'status': 'restarting', 'notes': ['model_restart']}, 202);
    }
    return json({'error': {'message': 'no'}}, 404);
  }
}

void main() {
  Future<Api> api() async {
    Texts.use('en');
    SharedPreferences.setMockInitialValues({});
    final s = await AppSettings.load(secrets: FakeSecretStore());
    await s.setServer(address: 'pc.local:7232', key: 'k');
    return Api(s);
  }

  Future<void> open(WidgetTester tester, Api a) async {
    await tester.pumpWidget(MaterialApp(home: ModelProfileScreen(api: a, step: Duration.zero, waitFor: const Duration(seconds: 5))));
    await tester.pumpAndSettle();
  }

  test('the answer of the PC becomes profiles: the name, the model without folders, the summary, the values', () {
    final list = LoadProfile.from({'load': FakePc().profiles});
    expect(list.map((p) => p.modelName), ['Qwen4-35B-A3B-darrellbest-0.7', 'Muse-Glimmer-1.5-30B-NVFP4-Uncensored', 'gone']);
    expect(list[0].summary, '256K · int8 · spec 7');
    expect(list[0].values['engine.ple-io'], 'ram');
    expect(list[0].hasVoice, isTrue);
    expect(list[1].hasVoice, isFalse);
    expect(list[1].isDefault, isTrue);
    expect(list[2].modelMissing, isTrue);
  });

  testWidgets('the page shows the model in use and the profiles, with the default chosen and a profile whose file is gone marked', (tester) async {
    final pc = FakePc();
    await http.runWithClient(() async {
      await open(tester, await api());
      expect(find.text('Qwen4-35B-A3B-heretic22-0.7'), findsOneWidget);
      expect(find.text('Qwen4 DarrellBest · intell. 96,7 · senza censura · 545 t/s'), findsOneWidget);
      expect(find.textContaining('The model file is gone'), findsOneWidget);
      final load = tester.widget<FilledButton>(find.byKey(const ValueKey('mp-load')));
      expect(load.onPressed, isNotNull);                  // the default profile (Muse) is chosen and its file is there
    }, () => MockClient(pc.handle));
  });

  testWidgets('a profile is loaded only after a yes: its voice is written, its values and model are sent, and the page waits until the PC answers with it loaded', (tester) async {
    final pc = FakePc();
    await http.runWithClient(() async {
      await open(tester, await api());
      await tester.tap(find.byKey(const ValueKey('mp-Qwen4 DarrellBest · intell. 96,7 · senza censura · 545 t/s')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('mp-load')));
      await tester.pumpAndSettle();
      expect(find.textContaining('Load'), findsWidgets);
      expect(pc.calls.contains('POST /api/loader/load'), isFalse);     // nothing is sent before the yes
      await tester.tap(find.widgetWithText(FilledButton, 'Load').last);
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('mp-message')), findsOneWidget);
      expect(find.textContaining('is loaded.'), findsOneWidget);
      expect(find.text('Qwen4-35B-A3B-darrellbest-0.7'), findsOneWidget);
    }, () => MockClient(pc.handle));
    expect(pc.bodies['POST /api/profiles'], {'action': 'use', 'name': 'Qwen4 DarrellBest · intell. 96,7 · senza censura · 545 t/s'});
    final sent = pc.bodies['POST /api/loader/load']!;
    expect(sent['model'], 'E:/Modelli/basalt/v2/Qwen/Qwen4-35B-A3B-darrellbest-0.7.basalt');
    expect(sent['values'], {'engine.max-context': 262144, 'engine.kv': 'int8', 'engine.ple-io': 'ram'});
    expect(pc.calls.indexOf('POST /api/profiles'), lessThan(pc.calls.indexOf('POST /api/loader/load')));
  });

  testWidgets('a profile without voice writes no voice, and a No at the question sends nothing', (tester) async {
    final pc = FakePc();
    await http.runWithClient(() async {
      await open(tester, await api());
      await tester.tap(find.byKey(const ValueKey('mp-load')));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Cancel'));
      await tester.pumpAndSettle();
      expect(pc.calls.contains('POST /api/loader/load'), isFalse);
      await tester.tap(find.byKey(const ValueKey('mp-load')));
      await tester.pumpAndSettle();
      await tester.tap(find.widgetWithText(FilledButton, 'Load').last);
      await tester.pumpAndSettle();
    }, () => MockClient(pc.handle));
    expect(pc.calls.contains('POST /api/profiles'), isFalse);
    expect(pc.bodies['POST /api/loader/load']!['model'], contains('Muse-Glimmer'));
  });

  testWidgets('a refusal of the PC is shown as the PC says it and the page does not wait', (tester) async {
    final pc = FakePc(loadStatus: 422, loadBody: {'error': {'message': 'The model does not fit: 3 GB are missing.', 'code': 'does_not_fit'}});
    await http.runWithClient(() async {
      await open(tester, await api());
      await tester.tap(find.byKey(const ValueKey('mp-load')));
      await tester.pumpAndSettle();
      await tester.tap(find.widgetWithText(FilledButton, 'Load').last);
      await tester.pumpAndSettle();
      expect(find.text('The PC did not load the profile: The model does not fit: 3 GB are missing.'), findsOneWidget);
    }, () => MockClient(pc.handle));
    expect(pc.calls.where((c) => c == 'GET /health').length, 1);         // read when the page opened, and no wait after the refusal
  });

  testWidgets('a profile whose model file is gone cannot be loaded', (tester) async {
    final pc = FakePc();
    await http.runWithClient(() async {
      await open(tester, await api());
      await tester.tap(find.byKey(const ValueKey('mp-Old one')));
      await tester.pumpAndSettle();
      expect(tester.widget<FilledButton>(find.byKey(const ValueKey('mp-load'))).onPressed, isNull);
    }, () => MockClient(pc.handle));
  });
}
