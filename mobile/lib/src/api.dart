import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;

import 'i18n.dart';
import 'settings.dart';

class ApiError implements Exception {
  ApiError(this.status, this.message, {this.code = '', this.notes = 0});
  final int status;
  final String message;
  final String code;

  /// With the code `ask_notes`: how many notes were learned only from what is being deleted.
  final int notes;
  @override
  String toString() => message;
}

/// The PC's answer to "load the avatar now": `message` says why not, in the app's language.
class AvatarEnsure {
  const AvatarEnsure(this.ok, {this.reason = '', this.message = ''});
  final bool ok;
  final String reason;
  final String message;
}

class Download {
  Download(this.name, this.bytes);
  final String name;
  final List<int> bytes;
}

/// The server's routes, with this phone's key. Nothing here is cached: the PC is the one place the conversations live.
class Api {
  Api(this.settings);
  final AppSettings settings;

  Uri uri(String path, [Map<String, String>? query]) {
    final base = settings.base;
    if (base == null) throw ApiError(0, Texts.t('err.network'));
    return base.replace(path: path.startsWith('/') ? path : '/$path', queryParameters: query);
  }

  Map<String, String> get headers => {'Authorization': 'Bearer ${settings.key}'};

  Never _fail(http.Response r) {
    String message = Texts.t('err.http', [r.statusCode]);
    String code = '';
    int notes = 0;
    try {
      final j = jsonDecode(utf8.decode(r.bodyBytes));
      final e = j is Map ? j['error'] : null;
      if (e is Map) {
        message = '${e['message'] ?? message}';
        code = '${e['code'] ?? ''}';
        if (e['notes'] is int) notes = e['notes'] as int;
      }
    } catch (_) {}
    if (r.statusCode == 401) message = Texts.t('err.unauthorized');
    throw ApiError(r.statusCode, message, code: code, notes: notes);
  }

  Future<http.Response> _send(Future<http.Response> Function() call) async {
    try {
      return await call();
    } on SocketException {
      throw ApiError(0, Texts.t('err.network'));
    } on http.ClientException {
      throw ApiError(0, Texts.t('err.network'));
    }
  }

  Future<Map<String, dynamic>> get(String path, {Map<String, String>? query}) async {
    final r = await _send(() => http.get(uri(path, query), headers: headers));
    if (r.statusCode >= 400) _fail(r);
    final j = jsonDecode(utf8.decode(r.bodyBytes));
    return j is Map<String, dynamic> ? j : <String, dynamic>{'value': j};
  }

  Future<Map<String, dynamic>> post(String path, [Map<String, dynamic>? body]) async {
    final r = await _send(() => http.post(uri(path), headers: {...headers, 'Content-Type': 'application/json'}, body: jsonEncode(body ?? {})));
    if (r.statusCode >= 400) _fail(r);
    if (r.bodyBytes.isEmpty) return {};
    final j = jsonDecode(utf8.decode(r.bodyBytes));
    return j is Map<String, dynamic> ? j : <String, dynamic>{'value': j};
  }

  /// Asks the PC to load the avatar when it loads on request, and waits until it is loaded (a first load takes a while). A PC that does not
  /// have the route loads it with its model, so that is a yes.
  Future<AvatarEnsure> ensureAvatar({int waitS = 60}) async {
    final r = await _send(() => http.post(uri('/api/voice/avatar/ensure'), headers: {...headers, 'Content-Type': 'application/json'}, body: jsonEncode({'wait_s': waitS})));
    Map<dynamic, dynamic> j = {};
    try {
      final d = jsonDecode(utf8.decode(r.bodyBytes));
      if (d is Map) j = d;
    } catch (_) {}
    if (r.statusCode == 404 || (r.statusCode == 200 && j['ok'] == true)) return const AvatarEnsure(true);
    if (r.statusCode == 401) _fail(r);
    String text = '${(Texts.language == 'it' ? j['message_it'] : j['message']) ?? ''}';
    final e = j['error'];
    if (text.isEmpty && e is Map) text = '${e['message'] ?? ''}';
    return AvatarEnsure(false, reason: '${j['reason'] ?? ''}', message: text.isEmpty ? Texts.t('err.http', [r.statusCode]) : text);
  }

  /// What the plans ask the person now (an approval, a value), oldest first.
  Future<List<Map<String, dynamic>>> humanRequests() async {
    final r = await get('/api/plans/human');
    return [for (final m in (r['requests'] as List?) ?? const []) if (m is Map) Map<String, dynamic>.from(m)];
  }

  /// The person's answers to all the questions of a plan, sent together: step id -> `true` or `false` for an approval, the text for a value.
  Future<void> answerHumanAll(String planId, Map<String, Object> answers) =>
      post('/api/plans/${Uri.encodeComponent(planId)}/events', {'type': 'plan:answers', 'answers': answers, 'actor': 'user'});

  /// Tells the app that its address and key are good, and the name of the key.
  Future<Map<String, dynamic>> hello() => get('/api/remote/hello');

  Future<Download> download(String path, [Map<String, String>? query]) async {
    final r = await _send(() => http.get(uri(path, query), headers: headers));
    if (r.statusCode >= 400) _fail(r);
    var name = 'file';
    final disposition = r.headers['content-disposition'] ?? '';
    final star = RegExp(r"filename\*=UTF-8''([^;]+)").firstMatch(disposition);
    final plain = RegExp(r'filename="?([^";]+)"?').firstMatch(disposition);
    if (star != null) {
      name = Uri.decodeComponent(star.group(1)!);
    } else if (plain != null) {
      name = plain.group(1)!;
    }
    return Download(name, r.bodyBytes);
  }

  /// A file attached to a conversation: the bytes are the body of the request, the name is in the address.
  Future<Map<String, dynamic>> upload(String sid, String name, List<int> bytes) async {
    final target = uri('/api/attachments', {'session': sid, 'name': name});
    final r = await _send(() => http.post(target, headers: {...headers, 'Content-Type': 'application/octet-stream'}, body: bytes));
    if (r.statusCode >= 400) _fail(r);
    final j = jsonDecode(utf8.decode(r.bodyBytes));
    return (j is Map && j['attachment'] is Map) ? Map<String, dynamic>.from(j['attachment'] as Map) : <String, dynamic>{};
  }
}
