/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

package org.mozilla.gecko.annotationProcessors;

import java.io.File;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Paths;
import java.util.Set;
import javax.annotation.processing.AbstractProcessor;
import javax.annotation.processing.RoundEnvironment;
import javax.annotation.processing.SupportedAnnotationTypes;
import javax.annotation.processing.SupportedOptions;
import javax.lang.model.SourceVersion;
import javax.lang.model.element.Element;
import javax.lang.model.element.NestingKind;
import javax.lang.model.element.TypeElement;
import javax.tools.Diagnostic;
import org.mozilla.gecko.annotationProcessors.classloader.ClassWithOptions;
import org.mozilla.gecko.annotationProcessors.model.JavacType;

@SupportedAnnotationTypes("*")
@SupportedOptions({"jni.sources", "jni.headers", "jni.stamp"})
public class JniProcessor extends AbstractProcessor {
  private boolean mDone;

  @Override
  public SourceVersion getSupportedSourceVersion() {
    return SourceVersion.latestSupported();
  }

  @Override
  public boolean process(Set<? extends TypeElement> annotations, RoundEnvironment env) {
    if (mDone) {
      return false;
    }
    mDone = true;

    final String qualifier = processingEnv.getOptions().get("jni.sources");
    final String headerDir = processingEnv.getOptions().get("jni.headers");
    new File(qualifier).mkdirs();
    new File(headerDir).mkdirs();

    int ret = 0;
    final StringBuilder generated = new StringBuilder();
    try {
      for (Element root : env.getRootElements()) {
        if (!(root instanceof TypeElement)) {
          continue;
        }
        final TypeElement type = (TypeElement) root;
        if (type.getNestingKind() != NestingKind.TOP_LEVEL) {
          continue;
        }
        final JavacType jtype = JavacType.of(processingEnv, type);
        final ClassWithOptions annotatedClass =
            new ClassWithOptions(jtype, jtype.getSimpleName(), jtype.getBuildFlag());
        if (!annotatedClass.hasGenerated()) {
          continue;
        }
        ret |= AnnotationProcessor.generateFiles(annotatedClass, qualifier, headerDir);
        generated.append(annotatedClass.generatedName).append('\n');
      }
    } catch (RuntimeException e) {
      processingEnv.getMessager().printMessage(Diagnostic.Kind.ERROR, "JniProcessor: " + e);
      throw e;
    }
    if (ret != 0) {
      processingEnv.getMessager().printMessage(Diagnostic.Kind.ERROR, "JniProcessor: write failed");
      return false;
    }
    final String stamp = processingEnv.getOptions().get("jni.stamp");
    if (stamp != null) {
      try {
        Files.write(Paths.get(stamp), generated.toString().getBytes(StandardCharsets.UTF_8));
      } catch (IOException e) {
        processingEnv.getMessager().printMessage(Diagnostic.Kind.ERROR, "JniProcessor: " + e);
      }
    }
    return false;
  }
}
