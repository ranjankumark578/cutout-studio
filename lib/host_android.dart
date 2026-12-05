import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_inappwebview/flutter_inappwebview.dart';

import 'save.dart';

class AndroidHost extends StatelessWidget {
  const AndroidHost({super.key, required this.url});
  final String url;

  @override
  Widget build(BuildContext context) {
    return InAppWebView(
      initialUrlRequest: URLRequest(url: WebUri(url)),
      initialSettings: InAppWebViewSettings(
        javaScriptEnabled: true,
        useShouldOverrideUrlLoading: true,
        mediaPlaybackRequiresUserGesture: false,
        supportZoom: false,
        javaScriptCanOpenWindowsAutomatically: false,
        allowFileAccess: false,
        useHybridComposition: true,
      ),
      onWebViewCreated: (controller) {
        controller.addJavaScriptHandler(
          handlerName: 'saveFile',
          callback: (args) async {
            final name = args[0] as String;
            final bytes = base64Decode(args[1] as String);
            return await saveCutout(name, bytes);
          },
        );
      },
      shouldOverrideUrlLoading: (controller, action) async {
        final host = action.request.url?.host;
        return host == '127.0.0.1'
            ? NavigationActionPolicy.ALLOW
            : NavigationActionPolicy.CANCEL;
      },
      onPermissionRequest: (controller, request) async => PermissionResponse(
        resources: const [],
        action: PermissionResponseAction.DENY,
      ),
    );
  }
}
