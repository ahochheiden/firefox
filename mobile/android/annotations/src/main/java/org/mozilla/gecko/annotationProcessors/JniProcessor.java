/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

package org.mozilla.gecko.annotationProcessors;

import com.sun.source.tree.CompilationUnitTree;
import com.sun.source.tree.ImportTree;
import com.sun.source.util.Trees;
import java.io.File;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Paths;
import java.util.HashSet;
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
import org.mozilla.gecko.annotationProcessors.model.JMember;
import org.mozilla.gecko.annotationProcessors.model.JType;
import org.mozilla.gecko.annotationProcessors.model.JavacType;
import org.mozilla.gecko.annotationProcessors.utils.GeneratableElementIterator;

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
        checkImports(type, annotatedClass);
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

  private void checkImports(TypeElement type, ClassWithOptions annotatedClass) {
    final CompilationUnitTree unit =
        Trees.instance(processingEnv).getPath(type).getCompilationUnit();
    final Set<String> unresolved = new HashSet<>();
    for (ImportTree imp : unit.getImports()) {
      final String name = imp.getQualifiedIdentifier().toString();
      if (imp.isStatic() || name.endsWith(".*")) {
        continue;
      }
      if (processingEnv.getElementUtils().getTypeElement(name) == null) {
        unresolved.add(name.substring(name.lastIndexOf('.') + 1));
      }
    }
    if (unresolved.isEmpty()) {
      return;
    }
    final Set<String> used = new HashSet<>();
    collectUsedNames(annotatedClass, used);
    used.retainAll(unresolved);
    if (!used.isEmpty()) {
      throw new IllegalStateException(
          type.getQualifiedName()
              + " uses "
              + used
              + " in wrapped declarations, but the import of each is unresolved");
    }
  }

  private static void collectUsedNames(ClassWithOptions annotatedClass, Set<String> used) {
    final GeneratableElementIterator iterator = new GeneratableElementIterator(annotatedClass);
    while (iterator.hasNext()) {
      final JMember member = iterator.next().getMember();
      for (JType t : member.getParameterTypes()) {
        addNames(t, used);
      }
      addNames(member.getType(), used);
    }
    for (ClassWithOptions inner : iterator.getInnerClasses()) {
      collectUsedNames(inner, used);
    }
  }

  private static void addNames(JType type, Set<String> used) {
    while (type.isArray()) {
      type = type.getComponentType();
    }
    for (JType t = type; t != null; t = t.getEnclosingClass()) {
      used.add(t.getSimpleName());
    }
  }
}
