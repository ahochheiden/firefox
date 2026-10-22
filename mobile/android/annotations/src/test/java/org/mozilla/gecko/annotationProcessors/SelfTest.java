/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

package org.mozilla.gecko.annotationProcessors;

import com.sun.source.util.JavacTask;
import java.io.File;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.Locale;
import javax.lang.model.element.TypeElement;
import javax.lang.model.type.TypeKind;
import javax.lang.model.util.Elements;
import javax.lang.model.util.Types;
import javax.tools.JavaCompiler;
import javax.tools.StandardJavaFileManager;
import javax.tools.ToolProvider;
import org.mozilla.gecko.annotationProcessors.model.JMember;
import org.mozilla.gecko.annotationProcessors.model.JType;
import org.mozilla.gecko.annotationProcessors.utils.Utils;

/** Checks the JNI descriptors and API level lookups against the SDK the build uses. */
public class SelfTest {
  private static void check(String what, Object expected, Object actual) {
    if (!expected.equals(actual)) {
      throw new AssertionError(what + ": expected " + expected + ", got " + actual);
    }
  }

  public static void main(String[] args) throws Exception {
    final File androidJar = new File(args[0]);
    final ApiVersions versions = new ApiVersions(new File(args[1]));

    final JavaCompiler compiler = ToolProvider.getSystemJavaCompiler();
    final StandardJavaFileManager fileManager =
        compiler.getStandardFileManager(null, Locale.ROOT, StandardCharsets.UTF_8);
    final JavacTask task =
        (JavacTask)
            compiler.getTask(
                null,
                fileManager,
                null,
                Arrays.asList("-proc:none", "-classpath", androidJar.getPath()),
                null,
                null);
    final Elements elements = task.getElements();
    final Types types = task.getTypes();

    final JType version =
        JType.of(elements, types, elements.getTypeElement("android.os.Build.VERSION"));
    check("nested class name", "android.os.Build$VERSION", version.getName());
    check("nested class descriptor", "Landroid/os/Build$VERSION;", Utils.getClassDescriptor(version));
    check("void", "void", version.voidType().getName());

    final JType ints =
        JType.of(elements, types, types.getArrayType(types.getPrimitiveType(TypeKind.INT)), "int[]");
    check("primitive array descriptor", "[I", Utils.getClassDescriptor(ints));

    final TypeElement string = elements.getTypeElement("java.lang.String");
    final JType strings =
        JType.of(
            elements, types, types.getArrayType(types.getArrayType(string.asType())), "String[][]");
    check("object array descriptor", "[[Ljava/lang/String;", Utils.getClassDescriptor(strings));

    final JType bundle = JType.of(elements, types, elements.getTypeElement("android.os.Bundle"));
    JMember putString = null;
    for (JMember member : bundle.getAllMembers()) {
      if (member.getName().equals("putString") && member.getParameterTypes().size() == 2) {
        putString = member;
      }
    }
    check("method signature", "(Ljava/lang/String;Ljava/lang/String;)V", Utils.getSignature(putString));
    fileManager.close();

    check("field version", 21, versions.getFieldVersion("android/os/Build$VERSION_CODES", "LOLLIPOP"));
    check("method version", 21, versions.getMethodVersion("android/view/View", "setElevation", "(F)V"));
    check(
        "inherited method version",
        21,
        versions.getMethodVersion("android/widget/Button", "setElevation", "(F)V"));
    check(
        "method version from the class",
        1,
        versions.getMethodVersion(
            "android/os/Bundle", "putString", "(Ljava/lang/String;Ljava/lang/String;)V"));
    check("unknown member", -1, versions.getMethodVersion("android/view/View", "noSuchMethod", "()V"));
  }
}
