import 'package:flutter/material.dart';

import 'i18n.dart';
import 'settings.dart';
import 'tts_voices.dart';
import 'voice.dart';

/// The reading voices of the phone's speech engine: the person picks the languages that matter, hears each voice, and chooses one for each language with a radio
/// button. A voice whose data is not on the phone is marked and cannot be chosen until it is: Android lets an app open the engine's screen to download or remove
/// voice data, not do it itself, so that is what the two buttons do. The list is read again when the app comes back from that screen.
class PhoneVoicesPanel extends StatefulWidget {
  const PhoneVoicesPanel({super.key, required this.settings, required this.voice, this.source});
  final AppSettings settings;
  final Voice voice;
  final TtsVoiceSource? source;

  @override
  State<PhoneVoicesPanel> createState() => _PhoneVoicesPanelState();
}

class _PhoneVoicesPanelState extends State<PhoneVoicesPanel> with WidgetsBindingObserver {
  late final TtsVoiceSource source = widget.source ?? TtsVoiceSource();
  PhoneVoices? data;
  String? problem;
  bool loading = true;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _load();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) _load();
  }

  Future<void> _load() async {
    try {
      final d = await source.load();
      if (mounted) setState(() { data = d; problem = null; loading = false; });
    } on Object catch (e) {
      if (mounted) setState(() { problem = '$e'; loading = false; });
    }
  }

  /// The languages shown: the person's choice, or, before any choice, the language of the app and of the speech.
  List<String> get chosen {
    final own = widget.settings.ttsLanguages;
    if (own.isNotEmpty) return own;
    final l = widget.settings.speechLocale;
    return {Texts.language, if (l.isNotEmpty) l.split(RegExp('[-_]')).first.toLowerCase()}.toList();
  }

  Future<void> _toggle(String code, bool on) async {
    final now = {...chosen};
    on ? now.add(code) : now.remove(code);
    await widget.settings.setTtsLanguages(now.toList()..sort());
    setState(() {});
  }

  Future<void> _open(Future<bool> Function() action) async {
    final ok = await action();
    if (!ok && mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(Texts.t('voices.noscreen'))));
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final d = data;
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text(Texts.t('voices.title'), style: theme.textTheme.titleSmall),
      if (d != null && d.engine.isNotEmpty) Text(Texts.t('voices.engine', [d.engine]), style: theme.textTheme.bodySmall),
      const SizedBox(height: 8),
      if (loading) const LinearProgressIndicator(),
      if (problem != null) ...[
        Text(Texts.t('voices.error', [problem!]), key: const ValueKey('voices-error'), style: TextStyle(color: theme.colorScheme.error)),
        TextButton(style: TextButton.styleFrom(minimumSize: const Size(48, 48)), onPressed: _load, child: Text(Texts.t('voices.retry'))),
      ],
      if (d != null && d.voices.isEmpty) Text(Texts.t('voices.none'), key: const ValueKey('voices-none')),
      if (d != null && d.voices.isNotEmpty) ..._body(d, theme),
      const SizedBox(height: 8),
      Wrap(spacing: 8, runSpacing: 8, children: [
        OutlinedButton(key: const ValueKey('voices-install'), style: OutlinedButton.styleFrom(minimumSize: const Size(48, 48)), onPressed: () => _open(source.openInstall), child: Text(Texts.t('voices.install'))),
        OutlinedButton(key: const ValueKey('voices-settings'), style: OutlinedButton.styleFrom(minimumSize: const Size(48, 48)), onPressed: () => _open(source.openSettings), child: Text(Texts.t('voices.settings'))),
      ]),
      Padding(padding: const EdgeInsets.only(top: 4), child: Text(Texts.t('voices.help'), style: theme.textTheme.bodySmall)),
    ]);
  }

  List<Widget> _body(PhoneVoices d, ThemeData theme) {
    final langs = d.languages.keys.toList()..sort((a, b) => languageName(a, Texts.language).compareTo(languageName(b, Texts.language)));
    final shown = chosen;
    return [
      Text(Texts.t('voices.languages'), style: theme.textTheme.labelLarge),
      Wrap(spacing: 8, runSpacing: 4, children: [
        for (final code in langs)
          FilterChip(
            key: ValueKey('lang-$code'),
            label: Text('${languageName(code, Texts.language)} (${d.languages[code]!.$1}/${d.languages[code]!.$2})'),
            selected: shown.contains(code),
            onSelected: (on) => _toggle(code, on),
          ),
      ]),
      for (final code in langs.where(shown.contains)) _language(code, d.of(code), theme),
    ];
  }

  Widget _language(String code, List<PhoneVoice> voices, ThemeData theme) {
    final current = widget.settings.ttsVoiceFor(code);
    final value = voices.any((v) => v.id == current && v.usable) ? current : '';
    return Padding(
      padding: const EdgeInsets.only(top: 12),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, key: ValueKey('voices-$code'), children: [
        Text(languageName(code, Texts.language), style: theme.textTheme.titleSmall),
        RadioGroup<String>(
          groupValue: value,
          onChanged: (v) => widget.settings.setTtsVoiceFor(code, v ?? '').then((_) => setState(() {})),
          child: Column(children: [
            RadioListTile<String>(contentPadding: EdgeInsets.zero, value: '', title: Text(Texts.t('voices.default'))),
            for (final v in voices) _voice(v),
          ]),
        ),
      ]),
    );
  }

  Widget _voice(PhoneVoice v) {
    final state = v.installed ? Texts.t('voices.on') : (v.network ? Texts.t('voices.online') : Texts.t('voices.off'));
    return RadioListTile<String>(
      key: ValueKey('voice-${v.id}'),
      contentPadding: EdgeInsets.zero,
      value: v.id,
      enabled: v.usable,
      title: Text(v.name, overflow: TextOverflow.ellipsis),
      subtitle: Text(state),
      secondary: ListenableBuilder(
        listenable: widget.voice,
        builder: (context, _) => IconButton(
          key: ValueKey('preview-${v.id}'),
          tooltip: Texts.t('voices.preview'),
          constraints: const BoxConstraints(minWidth: 48, minHeight: 48),
          icon: const Icon(Icons.play_arrow),
          onPressed: v.usable ? () => widget.voice.preview(v) : () => _open(source.openInstall),
        ),
      ),
    );
  }
}
