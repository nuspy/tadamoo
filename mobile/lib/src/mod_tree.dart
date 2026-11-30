import 'package:flutter/material.dart';

/// What the mods of a conversation draw, as the PC sends it: a tree of `{component, props, children}`. It is drawn here with the app's own widgets, as text, never as markup;
/// a press or a change is sent back with the key of its handler.
class ModTreeView extends StatelessWidget {
  const ModTreeView({super.key, required this.tree, required this.onPress});

  final Map<String, dynamic> tree;
  final void Function(String key, Object? value) onPress;

  static String? handler(Object? v) => v is Map && v[r'$handler'] is String ? v[r'$handler'] as String : null;

  @override
  Widget build(BuildContext context) => _node(context, tree);

  Widget _children(BuildContext context, Map<String, dynamic> n, {bool inline = false}) {
    final kids = [for (final c in (n['children'] as List? ?? const [])) _node(context, c)];
    return inline ? Wrap(children: kids) : Column(crossAxisAlignment: CrossAxisAlignment.start, children: kids);
  }

  Widget _node(BuildContext context, Object? raw) {
    if (raw is String || raw is num) return Text('$raw');
    if (raw is! Map) return const SizedBox.shrink();
    final n = Map<String, dynamic>.from(raw);
    final p = Map<String, dynamic>.from((n['props'] as Map?) ?? const {});
    final theme = Theme.of(context);
    switch (n['component']) {
      case 'Box':
        final row = p['flexDirection'] == 'row';
        final kids = [for (final c in (n['children'] as List? ?? const [])) _node(context, c)];
        final gap = p['gap'] is num ? (p['gap'] as num).clamp(0, 6).toDouble() * 4 : 0.0;
        final spaced = <Widget>[for (var i = 0; i < kids.length; i++) ...[if (i > 0 && gap > 0) SizedBox(width: row ? gap : 0, height: row ? 0 : gap), kids[i]]];
        return row ? Wrap(spacing: gap, runSpacing: gap, crossAxisAlignment: WrapCrossAlignment.center, children: kids) : Column(crossAxisAlignment: CrossAxisAlignment.start, children: spaced);
      case 'Text':
        final style = TextStyle(
          fontWeight: p['bold'] == true ? FontWeight.w700 : null,
          fontStyle: p['italic'] == true ? FontStyle.italic : null,
          color: p['dimColor'] == true ? theme.hintColor : null,
          decoration: p['underline'] == true ? TextDecoration.underline : null,
        );
        return Text.rich(TextSpan(style: style, children: [for (final c in (n['children'] as List? ?? const [])) TextSpan(text: c is String || c is num ? '$c' : '')]));
      case 'Code':
        return Container(
          width: double.infinity,
          padding: const EdgeInsets.all(8),
          decoration: BoxDecoration(color: theme.colorScheme.surfaceContainerHighest, borderRadius: BorderRadius.circular(6)),
          child: SelectableText([for (final c in (n['children'] as List? ?? const [])) if (c is String || c is num) '$c'].join(), style: const TextStyle(fontFamily: 'monospace', fontSize: 12)),
        );
      case 'Markdown':
        return Text([for (final c in (n['children'] as List? ?? const [])) if (c is String || c is num) '$c'].join());
      case 'Button':
        final key = handler(p['onPress']);
        return ConstrainedBox(
          constraints: const BoxConstraints(minHeight: 48, minWidth: 48),
          child: OutlinedButton(onPressed: key == null ? null : () => onPress(key, null), child: _children(context, n, inline: true)),
        );
      case 'Input':
        final change = handler(p['onInput']);
        final submit = handler(p['onSubmit']);
        return ConstrainedBox(
          constraints: const BoxConstraints(minHeight: 48),
          child: TextFormField(
            initialValue: p['value'] == null ? '' : '${p['value']}',
            decoration: InputDecoration(hintText: p['placeholder'] == null ? null : '${p['placeholder']}', border: const OutlineInputBorder()),
            onChanged: change == null ? null : (v) => onPress(change, v),
            onFieldSubmitted: submit == null ? null : (v) => onPress(submit, v),
          ),
        );
      case 'Select':
        final change = handler(p['onSelect']) ?? handler(p['onChange']);
        final options = [for (final o in (p['options'] as List? ?? const [])) if (o is Map) (value: '${o['value'] ?? o['label']}', label: '${o['label'] ?? o['value']}') else (value: '$o', label: '$o')];
        final current = p['value'] == null ? null : '${p['value']}';
        return DropdownButton<String>(
          value: options.any((o) => o.value == current) ? current : null,
          items: [for (final o in options) DropdownMenuItem(value: o.value, child: Text(o.label))],
          onChanged: change == null ? null : (v) => onPress(change, v),
        );
      default:
        return _children(context, n);
    }
  }
}
