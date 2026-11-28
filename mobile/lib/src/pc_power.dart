import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

/// What the Raspberry says about the PC: on, off (or asleep, or starting), or nothing because the Raspberry itself does not answer.
enum PcState { on, off, unknown }

/// What a command (`wake`, `sleep`, `off`) got back: `ok` is only "the Raspberry did it", never "the PC is already there".
class PcAnswer {
  const PcAnswer(this.ok, {this.detail = ''});
  final bool ok;
  final String detail;
}

/// The Raspberry's full status: the state of the PC, what it says of the PC (`pc_dettagli`) and of itself (`raspberry`), and `error` when the PC is on but the Raspberry cannot read it.
class PcReport {
  const PcReport(this.state, {this.pc = const {}, this.raspberry = const {}, this.error = ''});
  final PcState state;
  final Map<String, dynamic> pc;
  final Map<String, dynamic> raspberry;
  final String error;
}

enum WakePhase { sending, waitingPc, waitingServer, done, noRaspberry, wakeFailed, pcTimeout, serverTimeout, cancelled }

/// Reaches the Raspberry that switches the PC on and off, on the Tailscale network. It is never the PC: a PC that is off does not answer.
class PcPower {
  PcPower({String address = ''}) : bases = parse(address);

  /// The two equivalent addresses of the Raspberry, tried in order when none was written.
  static const defaultAddresses = ['http://raspstart:8787', 'http://100.115.57.1:8787'];

  final List<Uri> bases;

  /// `name:port` or `http://name:port`; empty gives the defaults; an address that is not one gives none.
  static List<Uri> parse(String address) {
    var text = address.trim();
    if (text.isEmpty) return [for (final a in defaultAddresses) Uri.parse(a)];
    if (!text.contains('://')) text = 'http://$text';
    final uri = Uri.tryParse(text);
    if (uri == null || uri.host.isEmpty || (uri.scheme != 'http' && uri.scheme != 'https')) return const [];
    return [Uri(scheme: uri.scheme, host: uri.host, port: uri.hasPort ? uri.port : null)];
  }

  /// The JSON of one route from the first address that answers; null when none does. An answer with an error code still counts: the Raspberry is there.
  Future<({int status, Map<String, dynamic> body})?> _call(String route, Duration timeout, [Map<String, String>? query]) async {
    for (final base in bases) {
      try {
        final r = await http.get(base.replace(path: route, queryParameters: query)).timeout(timeout);
        Map<String, dynamic> body = {};
        try {
          final j = jsonDecode(utf8.decode(r.bodyBytes));
          if (j is Map<String, dynamic>) body = j;
        } catch (_) {}
        return (status: r.statusCode, body: body);
      } on Exception {
        continue;
      }
    }
    return null;
  }

  Future<PcState> status() async {
    final r = await _call('/status', const Duration(seconds: 4), {'breve': '1'});
    if (r == null || r.status >= 400) return PcState.unknown;
    return '${r.body['pc']}' == 'acceso' ? PcState.on : PcState.off;
  }

  /// The full status, which takes the Raspberry a few seconds; null when it does not answer.
  Future<PcReport?> report() async {
    final r = await _call('/status', const Duration(seconds: 15));
    if (r == null || r.status >= 400) return null;
    final details = r.body['pc_dettagli'];
    final rasp = r.body['raspberry'];
    final failed = details is Map && details['errore'] != null;
    return PcReport('${r.body['pc']}' == 'acceso' ? PcState.on : PcState.off,
        pc: details is Map && !failed ? Map<String, dynamic>.from(details) : const {},
        raspberry: rasp is Map ? Map<String, dynamic>.from(rasp) : const {},
        error: failed ? '${details['errore']}' : '');
  }

  /// Null when the Raspberry does not answer at all.
  Future<PcAnswer?> command(String name) async {
    final r = await _call('/$name', const Duration(seconds: 10));
    if (r == null) return null;
    final ok = r.status < 400 && r.body['ok'] == true;
    return PcAnswer(ok, detail: '${r.body['dettaglio'] ?? ''}');
  }

  Future<PcAnswer?> wake() => command('wake');
  Future<PcAnswer?> sleep() => command('sleep');
  Future<PcAnswer?> off() => command('off');

  /// Switches the PC on and waits for it. The signal goes out once; then the status is read every [step] until the PC answers (up to [pcWait]), then
  /// [serverUp] every [step] until the server on the PC answers (up to [serverWait]), because Windows and its services need a while after the PC is awake.
  /// A PC that is already on skips the signal. [onPhase] reports each step; [cancelled] stops it.
  Future<WakePhase> wakeAndWait({
    required Future<bool> Function() serverUp,
    void Function(WakePhase)? onPhase,
    bool Function()? cancelled,
    Duration step = const Duration(seconds: 7),
    Duration pcWait = const Duration(minutes: 5),
    Duration serverWait = const Duration(minutes: 3),
    Future<void> Function(Duration) delay = _sleep,
  }) async {
    WakePhase end(WakePhase p) {
      onPhase?.call(p);
      return p;
    }

    bool stop() => cancelled?.call() ?? false;
    onPhase?.call(WakePhase.sending);
    final first = await status();
    if (first == PcState.unknown) return end(WakePhase.noRaspberry);
    if (first == PcState.off) {
      final sent = await wake();
      if (sent == null) return end(WakePhase.noRaspberry);
      if (!sent.ok) return end(WakePhase.wakeFailed);
    }
    onPhase?.call(WakePhase.waitingPc);
    var waited = Duration.zero;
    while (await status() != PcState.on) {
      if (stop()) return end(WakePhase.cancelled);
      if (waited >= pcWait) return end(WakePhase.pcTimeout);
      await delay(step);
      waited += step;
    }
    onPhase?.call(WakePhase.waitingServer);
    waited = Duration.zero;
    while (!await serverUp()) {
      if (stop()) return end(WakePhase.cancelled);
      if (waited >= serverWait) return end(WakePhase.serverTimeout);
      await delay(step);
      waited += step;
    }
    return end(WakePhase.done);
  }

  static Future<void> _sleep(Duration d) => Future<void>.delayed(d);
}
