import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart' show rootBundle;
import 'package:webview_flutter/webview_flutter.dart';

import 'api.dart';
import 'i18n.dart';

/// A Mermaid diagram drawn on the phone: the library that the PC's page uses runs in a web view that is not seen as a page, and the picture it makes is
/// shown here in the answer. The text of the diagram stays under it in a box that opens. A diagram the library refuses is sent to the server for a
/// repair, as the PC's page does, and only if that fails does the person see why it cannot be drawn.
class DiagramView extends StatefulWidget {
  const DiagramView({super.key, required this.source, required this.api});
  final String source;
  final Api api;

  @override
  State<DiagramView> createState() => _DiagramViewState();
}

/// The two assets that make a page: the template and the library.
Future<String> _template(bool dark, bool full, String source) async {
  final page = await rootBundle.loadString('assets/diagram/page.html');
  final library = await rootBundle.loadString('assets/diagram/mermaid.min.js');
  // a script ends at the first closing tag it contains, in a string as anywhere else: it is written so that the browser does not read it as one
  final safeLibrary = library.replaceAll('</script', r'<\/script');
  final safeSource = jsonEncode(source).replaceAll('</', r'<\/').replaceAll(' ', r' ').replaceAll(' ', r' ');
  return page
      .replaceFirst('/*MODE*/', full ? 'full' : 'fit')
      .replaceFirst('/*THEME*/', dark ? 'dark' : 'default')
      .replaceFirst('/*SOURCE*/', safeSource)
      .replaceFirst('/*MERMAID*/', safeLibrary);
}

Future<WebViewController> _controller(String html, {required bool zoom, required void Function(String) onMessage}) async {
  var loaded = false;
  final controller = WebViewController()
    ..setJavaScriptMode(JavaScriptMode.unrestricted)
    ..setBackgroundColor(Colors.transparent)
    ..addJavaScriptChannel('tdm', onMessageReceived: (m) => onMessage(m.message))
    // the page is loaded once; nothing it shows can take the view anywhere else
    ..setNavigationDelegate(NavigationDelegate(
      onPageFinished: (_) => loaded = true,
      onNavigationRequest: (request) => loaded ? NavigationDecision.prevent : NavigationDecision.navigate,
    ));
  await controller.enableZoom(zoom);
  await controller.loadHtmlString(html);
  return controller;
}

class _DiagramViewState extends State<DiagramView> {
  WebViewController? _view;
  double _height = 120;
  String? _error;
  var _repairs = 0;
  var _started = false;
  var _gone = false;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (_started) return;
    _started = true;
    _start(Theme.of(context).brightness == Brightness.dark);
  }

  @override
  void dispose() {
    _gone = true;
    super.dispose();
  }

  Future<void> _start(bool dark) async {
    try {
      final html = await _template(dark, false, widget.source);
      final view = await _controller(html, zoom: false, onMessage: _message);
      if (_gone) return;
      setState(() => _view = view);
    } catch (e) {
      if (!_gone) setState(() => _error = e.toString());
    }
  }

  void _message(String raw) {
    if (_gone) return;
    Map<String, dynamic> m;
    try {
      m = jsonDecode(raw) as Map<String, dynamic>;
    } catch (_) {
      return;
    }
    if (m['ok'] == true) {
      final h = (m['h'] as num?)?.toDouble();
      if (h != null && h > 0) setState(() { _height = h; _error = null; });
    } else if (m['err'] is String) {
      _repair(m['err'] as String);
    }
  }

  /// The server puts a refused diagram right (the technical session, else the loaded model); the new text is drawn in the same view.
  Future<void> _repair(String why) async {
    if (_repairs >= 2 || _view == null) {
      setState(() => _error = why);
      return;
    }
    _repairs++;
    try {
      final got = await widget.api.post('/api/diagram/fix', {'source': widget.source, 'error': why});
      final fixed = got['source'];
      if (fixed is String && fixed.trim().isNotEmpty && !_gone) {
        await _view!.runJavaScript('draw(${jsonEncode(fixed).replaceAll('</', r'<\/')})');
        return;
      }
    } catch (_) {/* the reason is shown below */}
    if (!_gone) setState(() => _error = why);
  }

  void _open() {
    Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) => _DiagramPage(source: widget.source)));
  }

  @override
  Widget build(BuildContext context) {
    final children = <Widget>[];
    if (_error == null && _view != null) {
      children.add(Stack(children: [
        // a finger on the picture scrolls the answer; the full-screen page is where it is moved and zoomed
        SizedBox(height: _height, child: IgnorePointer(child: WebViewWidget(controller: _view!))),
        Positioned(
          top: 0,
          right: 0,
          child: IconButton(icon: const Icon(Icons.open_in_full, size: 20), tooltip: Texts.t('chat.diagram.open'), onPressed: _open),
        ),
      ]));
    } else if (_error != null) {
      children.add(Padding(
        padding: const EdgeInsets.fromLTRB(12, 10, 12, 0),
        child: Text('${Texts.t('chat.diagram.error')}: $_error', style: const TextStyle(fontSize: 12.5, color: Colors.orangeAccent)),
      ));
    }
    children.add(ExpansionTile(
      leading: const Icon(Icons.account_tree_outlined),
      title: Text(Texts.t('chat.diagram')),
      children: [Padding(padding: const EdgeInsets.all(12), child: Text(widget.source, style: const TextStyle(fontFamily: 'monospace', fontSize: 12.5)))],
    ));
    return Card(margin: const EdgeInsets.symmetric(vertical: 6), child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: children));
  }
}

/// The diagram at its own size, to move with a finger and to pinch.
class _DiagramPage extends StatefulWidget {
  const _DiagramPage({required this.source});
  final String source;

  @override
  State<_DiagramPage> createState() => _DiagramPageState();
}

class _DiagramPageState extends State<_DiagramPage> {
  WebViewController? _view;
  var _started = false;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (_started) return;
    _started = true;
    final dark = Theme.of(context).brightness == Brightness.dark;
    () async {
      try {
        final view = await _controller(await _template(dark, true, widget.source), zoom: true, onMessage: (_) {});
        if (mounted) setState(() => _view = view);
      } catch (_) {/* the source is in the answer */}
    }();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: Text(Texts.t('chat.diagram.title'))),
      body: _view == null ? const Center(child: CircularProgressIndicator()) : WebViewWidget(controller: _view!),
    );
  }
}
