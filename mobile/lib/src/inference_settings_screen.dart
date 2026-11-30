import 'package:flutter/material.dart';

import 'api.dart';
import 'i18n.dart';
import 'settings.dart';

/// One setting of the screen as the PC gives it (`GET /api/inference/component/session/<id>`): its value, and whether it comes from the profile, is a
/// difference kept by this conversation (`override`) or was emptied here (`cleared`).
class InferenceField {
  InferenceField(this.key, this.type, this.value, this.origin, this.profileValue, {this.min, this.max});
  final String key;
  final String type; // level, number, integer
  final Object? value;
  final String origin; // profile, override, cleared
  final Object? profileValue;
  final num? min;
  final num? max;

  bool get changed => origin != 'profile';

  static InferenceField fromJson(Map<String, dynamic> j) =>
      InferenceField('${j['key']}', '${j['type']}', j['value'], '${j['from'] ?? 'profile'}', j['profile_value'], min: j['min'] as num?, max: j['max'] as num?);
}

/// The thinking level of one function (summaries, memory, routing...) as the PC gives it: the level, and where it comes from.
class FunctionLevel {
  FunctionLevel(this.name, this.key, this.labelIt, this.labelEn, this.value, this.origin, this.profileValue);
  final String name;
  final String key;
  final String labelIt;
  final String labelEn;
  final String? value; // null: no value, the provider's own
  final String origin; // profile, override, cleared
  final String? profileValue;

  bool get changed => origin != 'profile';
  String get label => Texts.language == 'en' ? labelEn : labelIt;

  static FunctionLevel fromJson(Map<String, dynamic> j) {
    final label = (j['label'] as Map?) ?? const {};
    return FunctionLevel('${j['name']}', '${j['key']}', '${label['it'] ?? j['name']}', '${label['en'] ?? j['name']}', j['value'] as String?,
        '${j['from'] ?? 'profile'}', j['profile_value'] as String?);
  }
}

/// The settings of a conversation as the PC gives them: the profile it follows, its fields, and the thinking level kept, used and offered.
class InferenceView {
  InferenceView(this.profileId, this.profileName, this.fields, this.saved, this.used, this.available, [this.functions = const []]);
  final String profileId;
  final String profileName;
  final List<InferenceField> fields;
  final String saved;
  final String used;
  final List<String> available;
  final List<FunctionLevel> functions;

  bool get mapped => saved.isNotEmpty && used.isNotEmpty && saved != used;

  static InferenceView fromJson(Map<String, dynamic> j) {
    final profile = (j['profile'] as Map?) ?? const {};
    final effort = (j['effort'] as Map?) ?? const {};
    return InferenceView(
      '${profile['id'] ?? ''}',
      '${profile['name'] ?? ''}',
      [for (final f in (j['fields'] as List?) ?? const []) if (f is Map) InferenceField.fromJson(Map<String, dynamic>.from(f))],
      '${effort['saved'] ?? ''}',
      '${effort['used'] ?? ''}',
      [for (final l in (effort['available'] as List?) ?? const []) '$l'],
      [for (final f in (j['functions'] as List?) ?? const []) if (f is Map) FunctionLevel.fromJson(Map<String, dynamic>.from(f))],
    );
  }
}

/// The inference settings of the open conversation, drawn here from the same data as the web and desktop pages: the profile it follows, the main
/// settings of how the model answers, and what this conversation changed in the profile drawn apart (red, a label and a way back).
class InferenceSettingsScreen extends StatefulWidget {
  const InferenceSettingsScreen({super.key, required this.settings, required this.sessionId});
  final AppSettings settings;
  final String sessionId;

  @override
  State<InferenceSettingsScreen> createState() => _InferenceSettingsScreenState();
}

class _InferenceSettingsScreenState extends State<InferenceSettingsScreen> {
  late final Api api = Api(widget.settings);
  InferenceView? view;
  List<Map<String, dynamic>> profiles = [];
  String? problem;
  bool busy = false;
  final Map<String, TextEditingController> controllers = {};

  String get _path => '/api/inference/component/session/${Uri.encodeComponent(widget.sessionId)}';

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    for (final c in controllers.values) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _load() async {
    if (widget.sessionId.isEmpty) {
      setState(() => problem = Texts.t('infset.none'));
      return;
    }
    try {
      final all = await api.get('/api/inference/profiles');
      final got = InferenceView.fromJson(await api.get(_path));
      if (!mounted) return;
      setState(() {
        profiles = [for (final p in (all['profiles'] as List?) ?? const []) if (p is Map) Map<String, dynamic>.from(p)];
        _show(got);
      });
    } on ApiError catch (e) {
      if (mounted) setState(() => problem = e.message);
    }
  }

  void _show(InferenceView next) {
    view = next;
    problem = null;
    for (final f in next.fields) {
      final text = f.type == 'level' || f.value == null ? '' : _plain(f.value);
      (controllers[f.key] ??= TextEditingController()).text = text;
    }
  }

  static String _plain(Object? v) => v is double && v == v.roundToDouble() ? v.toInt().toString() : '$v';

  Future<void> _change(Map<String, dynamic> body) async {
    setState(() => busy = true);
    try {
      final got = InferenceView.fromJson(await api.post(_path, body));
      if (mounted) setState(() => _show(got));
    } on ApiError catch (e) {
      if (mounted) setState(() => problem = e.message);
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  void _set(InferenceField f, String text) {
    final t = text.trim();
    if (t.isEmpty) {
      _change({'clear': [f.key]});
      return;
    }
    final n = num.tryParse(t);
    if (n == null) {
      setState(() => problem = Texts.t('infset.number', [Texts.t('infset.f.${f.key}')]));
      return;
    }
    _change({'set': {f.key: f.type == 'integer' ? n.toInt() : n.toDouble()}});
  }

  Widget _label(InferenceField f) {
    final theme = Theme.of(context);
    final red = theme.colorScheme.error;
    return Row(children: [
      Expanded(child: Text(Texts.t('infset.f.${f.key}'), style: theme.textTheme.bodyMedium)),
      if (f.changed) ...[
        Text(Texts.t(f.origin == 'cleared' ? 'infset.over.empty' : 'infset.over'), style: theme.textTheme.bodySmall?.copyWith(color: red, fontWeight: FontWeight.w600)),
        TextButton(
          style: TextButton.styleFrom(minimumSize: const Size(48, 48), foregroundColor: red),
          onPressed: busy ? null : () => _change({'reset': [f.key]}),
          child: Text(Texts.t('infset.back')),
        ),
      ],
    ]);
  }

  Widget _field(InferenceField f) {
    final red = Theme.of(context).colorScheme.error;
    final box = f.changed ? OutlineInputBorder(borderSide: BorderSide(color: red, width: 2)) : const OutlineInputBorder();
    Widget input;
    if (f.type == 'level') {
      final current = view!.saved;
      final options = <String>['', ...view!.available];
      input = DropdownButtonFormField<String>(
        initialValue: options.contains(current) ? current : '',
        isExpanded: true,
        decoration: InputDecoration(border: box, enabledBorder: box, helperText: view!.mapped ? Texts.t('infset.used', [view!.saved, view!.used]) : null),
        items: [for (final l in options) DropdownMenuItem(value: l, child: Text(l.isEmpty ? Texts.t('infset.level.own') : Texts.t('infset.level.$l')))],
        onChanged: busy ? null : (v) => _change(v == null || v.isEmpty ? {'clear': ['effort']} : {'set': {'effort': v}}),
      );
    } else {
      input = TextField(
        controller: controllers[f.key],
        keyboardType: const TextInputType.numberWithOptions(decimal: true, signed: true),
        decoration: InputDecoration(border: box, enabledBorder: box, hintText: f.profileValue == null ? Texts.t('infset.model') : _plain(f.profileValue)),
        enabled: !busy,
        onSubmitted: (t) => _set(f, t),
        onTapOutside: (_) {
          final t = controllers[f.key]?.text ?? '';
          final shown = f.value == null ? '' : _plain(f.value);
          if (t.trim() != shown) _set(f, t);
        },
      );
    }
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 4, 16, 8),
      child: Semantics(container: true, child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [_label(f), input])),
    );
  }

  /// One function's thinking level: a list of the levels with "no value" first; a difference from the profile is drawn in red with a way back.
  Widget _function(FunctionLevel f) {
    final theme = Theme.of(context);
    final red = theme.colorScheme.error;
    final box = f.changed ? OutlineInputBorder(borderSide: BorderSide(color: red, width: 2)) : const OutlineInputBorder();
    const levels = ['none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max'];
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 4, 16, 8),
      child: Semantics(
        container: true,
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Expanded(child: Text(f.label, style: theme.textTheme.bodyMedium)),
            if (f.changed) ...[
              Text(Texts.t(f.origin == 'cleared' ? 'infset.over.empty' : 'infset.over'), style: theme.textTheme.bodySmall?.copyWith(color: red, fontWeight: FontWeight.w600)),
              TextButton(
                style: TextButton.styleFrom(minimumSize: const Size(48, 48), foregroundColor: red),
                onPressed: busy ? null : () => _change({'reset': [f.key]}),
                child: Text(Texts.t('infset.back')),
              ),
            ],
          ]),
          DropdownButtonFormField<String>(
            initialValue: f.value ?? '',
            isExpanded: true,
            decoration: InputDecoration(border: box, enabledBorder: box),
            items: [
              DropdownMenuItem(value: '', child: Text(Texts.t('infset.fn.none'))),
              for (final l in levels) DropdownMenuItem(value: l, child: Text(Texts.t('infset.level.$l'))),
            ],
            onChanged: busy ? null : (v) => _change({'functions': {f.name: (v == null || v.isEmpty) ? null : v}}),
          ),
        ]),
      ),
    );
  }

  Widget _profile() {
    final v = view!;
    final ids = [for (final p in profiles) '${p['id']}'];
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 8),
      child: DropdownButtonFormField<String>(
        initialValue: ids.contains(v.profileId) ? v.profileId : null,
        isExpanded: true,
        decoration: InputDecoration(labelText: Texts.t('infset.profile'), border: const OutlineInputBorder()),
        items: [for (final p in profiles) DropdownMenuItem(value: '${p['id']}', child: Text('${p['name']}'))],
        onChanged: busy ? null : (id) => id == null ? null : _change({'profile': id}),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final v = view;
    return Scaffold(
      appBar: AppBar(title: Text(Texts.t('infset.title'))),
      body: SafeArea(
        child: v == null
            ? Center(child: problem == null ? const CircularProgressIndicator() : Padding(padding: const EdgeInsets.all(24), child: Text(problem!, textAlign: TextAlign.center)))
            : ListView(children: [
                _profile(),
                if (problem != null) Padding(padding: const EdgeInsets.symmetric(horizontal: 16), child: Text(problem!, style: TextStyle(color: Theme.of(context).colorScheme.error))),
                for (final f in v.fields) _field(f),
                if (v.functions.isNotEmpty) ...[
                  Padding(
                    padding: const EdgeInsets.fromLTRB(16, 16, 16, 4),
                    child: Text(Texts.t('infset.fn.title'), style: Theme.of(context).textTheme.titleMedium),
                  ),
                  Padding(
                    padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
                    child: Text(Texts.t('infset.fn.help'), style: Theme.of(context).textTheme.bodySmall),
                  ),
                  for (final f in v.functions) _function(f),
                ],
              ]),
      ),
    );
  }
}
