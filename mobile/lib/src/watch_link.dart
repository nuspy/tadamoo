import 'dart:async';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'i18n.dart';
import 'settings.dart';

/// What the watch link is doing, as the Kotlin service (WatchRelayService.kt) reports it.
class WatchStatus {
  const WatchStatus({this.running = false, this.watch = false, this.link = 'offline', this.phase = 'idle', this.problem = '', this.configured = false});
  final bool running;
  final bool watch;
  final String link;
  final String phase;
  final String problem;
  final bool configured;

  factory WatchStatus.from(Map<Object?, Object?>? m) => m == null
      ? const WatchStatus()
      : WatchStatus(
          running: m['running'] == true,
          watch: m['watch'] == true,
          link: '${m['link'] ?? 'offline'}',
          phase: '${m['phase'] ?? 'idle'}',
          problem: '${m['problem'] ?? ''}',
          configured: m['configured'] == true,
        );
}

/// The phone's side of the Galaxy Watch link. The service that carries the voice runs on its own (with the screen off), so it is handed the
/// address of the PC, the phone's key and the choices of the Avatar tab; the voice itself never passes through this code.
class WatchLink {
  WatchLink(this.settings, {MethodChannel? channel, bool? android})
      : _channel = channel ?? const MethodChannel('app.basalt/watch'),
        _android = android ?? Platform.isAndroid {
    _seen = _fingerprint();
    settings.addListener(_changed);
  }

  final AppSettings settings;
  final MethodChannel _channel;
  final bool _android;
  late String _seen;

  void dispose() => settings.removeListener(_changed);

  String get _lang {
    final l = settings.speechLocale;
    return l.isNotEmpty ? l.split(RegExp('[-_]')).first : Texts.language;
  }

  String _fingerprint() => [settings.watchLink, settings.base, settings.key, _lang, settings.avatarBrain, settings.avatarPersona].join('\u0001');

  void _changed() {
    final now = _fingerprint();
    if (now == _seen) return;
    _seen = now;
    apply();
  }

  /// The service is started or stopped as the setting says, and told what it needs.
  Future<void> apply() async {
    if (!_android) return;
    final base = settings.base;
    try {
      await _channel.invokeMethod<void>('apply', {
        'enabled': settings.watchLink && settings.configured,
        if (base != null) 'url': base.replace(scheme: base.scheme == 'https' ? 'wss' : 'ws', path: '/api/voice/gateway/ws').toString(),
        'key': settings.key,
        'lang': _lang,
        'brain': settings.avatarBrain,
        'persona': settings.avatarPersona,
      });
    } on PlatformException catch (e) {
      debugPrint('watch link: ${e.message}');
    } on MissingPluginException {
      // not on a phone
    }
  }

  Future<WatchStatus> status() async {
    try {
      return WatchStatus.from(await _channel.invokeMapMethod<Object?, Object?>('status'));
    } on PlatformException {
      return const WatchStatus();
    } on MissingPluginException {
      return const WatchStatus();
    }
  }
}

/// The switch in Settings, with what the link is doing under it (looked at every two seconds while the page is open).
class WatchLinkTile extends StatefulWidget {
  const WatchLinkTile({super.key, required this.settings, required this.link, this.every = const Duration(seconds: 2)});
  final AppSettings settings;
  final WatchLink link;
  final Duration every;

  @override
  State<WatchLinkTile> createState() => _WatchLinkTileState();
}

class _WatchLinkTileState extends State<WatchLinkTile> {
  WatchStatus status = const WatchStatus();
  Timer? _poll;

  @override
  void initState() {
    super.initState();
    _look();
    _poll = Timer.periodic(widget.every, (_) => _look());
  }

  @override
  void dispose() {
    _poll?.cancel();
    super.dispose();
  }

  Future<void> _look() async {
    final s = await widget.link.status();
    if (mounted) setState(() => status = s);
  }

  Future<void> _switch(bool on) async {
    await widget.settings.setWatchLink(on);
    await widget.link.apply();
    await _look();
    if (mounted) setState(() {});
  }

  static const _known = {'gateway_offline', 'voice_not_loaded', 'unauthorized', 'no_server'};

  String get _line {
    if (!widget.settings.watchLink) return Texts.t('watch.off');
    if (!widget.settings.configured) return Texts.t('watch.noserver');
    if (!status.running) return Texts.t('watch.starting');
    if (!status.watch) return Texts.t('watch.nowatch');
    if (status.problem.isNotEmpty) return _known.contains(status.problem) ? Texts.t('watch.problem.${status.problem}') : Texts.t('watch.problem.other', [status.problem]);
    return Texts.t(status.link == 'ready' ? 'watch.ready' : 'watch.pc');
  }

  @override
  Widget build(BuildContext context) {
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      SwitchListTile(
        key: const ValueKey('watch-switch'),
        contentPadding: EdgeInsets.zero,
        isThreeLine: true,
        title: Text(Texts.t('watch.title')),
        subtitle: Text(Texts.t('watch.help')),
        value: widget.settings.watchLink,
        onChanged: _switch,
      ),
      Padding(padding: const EdgeInsets.only(bottom: 8), child: Text(_line, key: const ValueKey('watch-state'), style: Theme.of(context).textTheme.bodySmall)),
    ]);
  }
}
