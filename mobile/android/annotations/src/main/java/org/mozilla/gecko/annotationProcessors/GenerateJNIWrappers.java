/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

package org.mozilla.gecko.annotationProcessors;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Paths;
import java.util.Arrays;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import javax.tools.Diagnostic;
import javax.tools.DiagnosticCollector;
import javax.tools.JavaCompiler;
import javax.tools.JavaFileObject;
import javax.tools.StandardJavaFileManager;
import javax.tools.ToolProvider;

public class GenerateJNIWrappers {
  private static final Set<String> TOLERATED_ERRORS =
      new HashSet<>(
          Arrays.asList(
              "compiler.err.doesnt.exist",
              "compiler.err.cant.resolve",
              "compiler.err.cant.resolve.args",
              "compiler.err.cant.resolve.location",
              "compiler.err.cant.resolve.location.args"));

  private static Map<String, String> parseOptions(String[] args) {
    if (args.length % 2 != 0) {
      throw new IllegalArgumentException("Unexpected argument: " + args[args.length - 1]);
    }
    final Map<String, String> options = new HashMap<>();
    for (int i = 0; i < args.length; i += 2) {
      if (!args[i].startsWith("--")) {
        throw new IllegalArgumentException("Unexpected argument: " + args[i]);
      }
      options.put(args[i].substring(2), args[i + 1]);
    }
    for (String required :
        Arrays.asList("android-jar", "source-path", "sources", "headers", "classes", "roots")) {
      if (!options.containsKey(required)) {
        throw new IllegalArgumentException("Missing --" + required);
      }
    }
    return options;
  }

  public static void main(String[] args) throws IOException {
    final Map<String, String> options = parseOptions(args);
    final List<String> roots =
        Files.readAllLines(Paths.get(options.get("roots")), StandardCharsets.UTF_8);

    final JavaCompiler compiler = ToolProvider.getSystemJavaCompiler();
    final DiagnosticCollector<JavaFileObject> diagnostics = new DiagnosticCollector<>();
    final StandardJavaFileManager fileManager =
        compiler.getStandardFileManager(diagnostics, Locale.ROOT, StandardCharsets.UTF_8);

    final JavaCompiler.CompilationTask task =
        compiler.getTask(
            null,
            fileManager,
            diagnostics,
            Arrays.asList(
                "-proc:only",
                "-implicit:none",
                "-encoding",
                "UTF-8",
                "-classpath",
                options.get("android-jar"),
                "-sourcepath",
                options.get("source-path"),
                "-Ajni.sources=" + options.get("sources"),
                "-Ajni.headers=" + options.get("headers"),
                "-Ajni.stamp=" + options.get("classes")),
            null,
            fileManager.getJavaFileObjectsFromStrings(roots));
    task.setProcessors(Arrays.asList(new JniProcessor()));
    try {
      task.call();
    } catch (RuntimeException e) {
      final Throwable cause = e.getCause() != null ? e.getCause() : e;
      System.err.println("Generating the JNI wrappers failed: " + cause.getMessage());
      System.exit(1);
    }

    int errors = 0;
    for (Diagnostic<? extends JavaFileObject> d : diagnostics.getDiagnostics()) {
      if (d.getKind() == Diagnostic.Kind.ERROR && !TOLERATED_ERRORS.contains(d.getCode())) {
        System.err.println(d);
        errors++;
      }
    }
    fileManager.close();
    if (errors > 0 || !Files.exists(Paths.get(options.get("classes")))) {
      System.err.println("Generating the JNI wrappers failed");
      System.exit(1);
    }
  }
}
