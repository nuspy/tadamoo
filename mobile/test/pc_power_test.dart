import 'dart:convert';

import 'package:basalt_mobile/src/i18n.dart';
import 'package:basalt_mobile/src/pc_power.dart';
import 'package:basalt_mobile/src/pc_power_screen.dart';
import 'package:basalt_mobile/src/settings.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'secret_fakes.dart';

http.Response json(Object body, [int status = 200]) => http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json'});

/// A Raspberry that answers for a PC which comes on after [onAfter] status reads once it was woken.
class FakeRaspberry {
  FakeRaspberry({this.pcOn = false, this.onAfter = 2, this.wakeOk = true});
  bool pcOn;
  int onAfter;
  bool wakeOk;
  bool woken = false;
  int reads = 0;
  final calls = <String>[];

  Future<http.Response> handle(http.Request r) async {
    calls.add(r.url.path);
    switch (r.url.path) {
      case '/status':
        if (woken && ++reads >= onAfter) pcOn = true;
        return json({'pc': pcOn ? 'acceso' : 'spento o irraggiungibile'});
      case '/wake':
        woken = wakeOk;
        return wakeOk ? json({'ok': true, 'azione': 'wake'}) : json({'ok': false, 'dettaglio': 'no cable'}, 500);
      case '/sleep':
      case '/off':
        return json({'ok': true, 'azione': r.url.path.substring(1)});
    }
    return json({'error': 'no'}, 404);
  }
}

void main() {
  Future<void> noWait(Duration _) async {}

  test('the address is name:port or a full address; empty gives the two defaults and a wrong one gives none', () {
    expect([for (final u in PcPower.parse('')) u.toString()], ['http://raspstart:8787', 'http://100.115.57.1:8787']);
    expect([for (final u in PcPower.parse('pi.local:9000')) u.toString()], ['http://pi.local:9000']);
    expect([for (final u in PcPower.parse('https://pi.example.com')) u.toString()], ['https://pi.example.com']);
    expect(PcPower.parse('ftp://x'), isEmpty);
  });

  test('the status reads on, off and the Raspberry not answering; the second address is tried when the first one does not answer', () async {
    final seen = <Uri>[];
    expect(
        await http.runWithClient(() => PcPower().status(), () => MockClient((r) async {
              seen.add(r.url);
              if (r.url.host == 'raspstart') throw http.ClientException('no route');
              return json({'pc': 'acceso'});
            })),
        PcState.on);
    expect([for (final u in seen) u.host], ['raspstart', '100.115.57.1']);
    expect(await http.runWithClient(() => PcPower().status(), () => MockClient((r) async => json({'pc': 'spento o irraggiungibile'}))), PcState.off);
    expect(await http.runWithClient(() => PcPower().status(), () => MockClient((r) async => throw http.ClientException('down'))), PcState.unknown);
  });

  test('a command is ok only when the Raspberry says so, carries its detail when it does not, and is null when nothing answers', () async {
    final pi = FakeRaspberry(wakeOk: false);
    final bad = await http.runWithClient(() => PcPower().wake(), () => MockClient(pi.handle));
    expect(bad!.ok, isFalse);
    expect(bad.detail, 'no cable');
    final good = await http.runWithClient(() => PcPower().off(), () => MockClient(pi.handle));
    expect(good!.ok, isTrue);
    expect(pi.calls, ['/wake', '/off']);
    expect(await http.runWithClient(() => PcPower().sleep(), () => MockClient((r) async => throw http.ClientException('down'))), isNull);
  });

  test('switching on sends the signal once, waits for the PC and then for the server, and reports each step', () async {
    final pi = FakeRaspberry(onAfter: 3);
    var serverReads = 0;
    final phases = <WakePhase>[];
    final end = await http.runWithClient(
        () => PcPower().wakeAndWait(serverUp: () async => ++serverReads >= 2, onPhase: phases.add, delay: noWait), () => MockClient(pi.handle));
    expect(end, WakePhase.done);
    expect(pi.calls.where((c) => c == '/wake').length, 1);
    expect(serverReads, 2);
    expect(phases, [WakePhase.sending, WakePhase.waitingPc, WakePhase.waitingServer, WakePhase.done]);
  });

  test('a PC that is already on gets no signal, but its server is still waited for', () async {
    final pi = FakeRaspberry(pcOn: true);
    var serverReads = 0;
    final end = await http.runWithClient(() => PcPower().wakeAndWait(serverUp: () async => ++serverReads >= 2, delay: noWait), () => MockClient(pi.handle));
    expect(end, WakePhase.done);
    expect(pi.calls.contains('/wake'), isFalse);
  });

  test('a PC that never comes on ends in a timeout without the signal being repeated; a server that never answers ends in its own timeout', () async {
    final pi = FakeRaspberry(onAfter: 1 << 30);
    var slept = Duration.zero;
    final end = await http.runWithClient(
        () => PcPower().wakeAndWait(serverUp: () async => true, delay: (d) async => slept += d), () => MockClient(pi.handle));
    expect(end, WakePhase.pcTimeout);
    expect(pi.calls.where((c) => c == '/wake').length, 1);
    expect(slept, greaterThanOrEqualTo(const Duration(minutes: 5)));
    final up = FakeRaspberry(pcOn: true);
    expect(await http.runWithClient(() => PcPower().wakeAndWait(serverUp: () async => false, delay: noWait), () => MockClient(up.handle)), WakePhase.serverTimeout);
  });

  test('without the Raspberry, or when it cannot send the signal, nothing waits', () async {
    expect(await http.runWithClient(() => PcPower().wakeAndWait(serverUp: () async => true, delay: noWait), () => MockClient((r) async => throw http.ClientException('down'))), WakePhase.noRaspberry);
    final pi = FakeRaspberry(wakeOk: false);
    expect(await http.runWithClient(() => PcPower().wakeAndWait(serverUp: () async => true, delay: noWait), () => MockClient(pi.handle)), WakePhase.wakeFailed);
  });

  test('a cancel stops the wait', () async {
    final pi = FakeRaspberry(onAfter: 1 << 30);
    var n = 0;
    final end = await http.runWithClient(
        () => PcPower().wakeAndWait(serverUp: () async => true, delay: noWait, cancelled: () => ++n > 2), () => MockClient(pi.handle));
    expect(end, WakePhase.cancelled);
  });

  Future<AppSettings> settings([Map<String, Object> extra = const {}]) async {
    Texts.use('en');
    SharedPreferences.setMockInitialValues(extra);
    return AppSettings.load(secrets: FakeSecretStore());
  }

  testWidgets('the page switches the PC on without asking the PC, shows the state and ends with the result', (tester) async {
    final s = await settings();
    final pi = FakeRaspberry(onAfter: 2);
    await http.runWithClient(() async {
      await tester.pumpWidget(MaterialApp(home: PcPowerScreen(settings: s, step: Duration.zero)));
      await tester.pumpAndSettle();
      expect(find.text('The PC is off, asleep or starting'), findsOneWidget);
      await tester.tap(find.byKey(const ValueKey('pc-wake')));
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('pc-message')), findsOneWidget);
      expect(find.text('The PC is on and TaDaMoo answers.'), findsOneWidget);
      expect(find.text('The PC is on'), findsOneWidget);
    }, () => MockClient(pi.handle));
    expect(pi.calls.where((c) => c == '/wake').length, 1);
  });

  testWidgets('the Status button asks the Raspberry again and says what it answered', (tester) async {
    final s = await settings();
    final pi = FakeRaspberry(pcOn: false);
    await http.runWithClient(() async {
      await tester.pumpWidget(MaterialApp(home: PcPowerScreen(settings: s)));
      await tester.pumpAndSettle();
      final before = pi.calls.where((c) => c == '/status').length;
      pi.pcOn = true;
      await tester.tap(find.byKey(const ValueKey('pc-status')));
      await tester.pumpAndSettle();
      expect(pi.calls.where((c) => c == '/status').length, before + 1);
      expect(find.byKey(const ValueKey('pc-message')), findsOneWidget);
      expect(find.text('The PC is on'), findsNWidgets(2));
    }, () => MockClient(pi.handle));
  });

  testWidgets('sleep and off ask first, send the command only after a yes and tell what was sent', (tester) async {
    final s = await settings();
    final pi = FakeRaspberry(pcOn: true);
    await http.runWithClient(() async {
      await tester.pumpWidget(MaterialApp(home: PcPowerScreen(settings: s)));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('pc-off')));
      await tester.pumpAndSettle();
      expect(find.text('Switch the PC off?'), findsOneWidget);
      await tester.tap(find.text('No'));
      await tester.pumpAndSettle();
      expect(pi.calls.contains('/off'), isFalse);
      await tester.tap(find.byKey(const ValueKey('pc-off')));
      await tester.pumpAndSettle();
      await tester.tap(find.widgetWithText(FilledButton, 'Switch off'));
      await tester.pump();
      await tester.pump(const Duration(seconds: 7));
      await tester.pumpAndSettle();
      expect(find.text('Command sent: the PC switches off in a few seconds.'), findsOneWidget);
    }, () => MockClient(pi.handle));
    expect(pi.calls.where((c) => c == '/off').length, 1);
  });

  testWidgets('when the PC is off the offer comes at once, and a yes starts the wait; when it is on or the Raspberry is silent a line says so', (tester) async {
    final s = await settings();
    final pi = FakeRaspberry(onAfter: 1);
    Widget app() => MaterialApp(key: UniqueKey(), home: Scaffold(body: Builder(builder: (c) => ElevatedButton(onPressed: () => offerWake(c, s, power: PcPower()), child: const Text('go')))));
    await http.runWithClient(() async {
      await tester.pumpWidget(app());
      await tester.tap(find.text('go'));
      await tester.pumpAndSettle();
      expect(find.text('The PC does not answer'), findsOneWidget);
      await tester.tap(find.widgetWithText(FilledButton, 'Switch on'));
      await tester.pumpAndSettle();
      expect(find.text('The PC is on and TaDaMoo answers.'), findsOneWidget);
    }, () => MockClient(pi.handle));
    expect(pi.calls.where((c) => c == '/wake').length, 1);
    await http.runWithClient(() async {
      await tester.pumpWidget(app());
      await tester.tap(find.text('go'));
      await tester.pumpAndSettle();
      expect(find.text('The PC is on but TaDaMoo does not answer: try again shortly.'), findsOneWidget);
    }, () => MockClient(FakeRaspberry(pcOn: true).handle));
    await http.runWithClient(() async {
      await tester.pumpWidget(app());
      await tester.tap(find.text('go'));
      await tester.pumpAndSettle();
      expect(find.text('The PC does not answer and neither does the Raspberry: check Tailscale on the phone.'), findsOneWidget);
    }, () => MockClient((r) async => throw http.ClientException('down')));
  });
}
