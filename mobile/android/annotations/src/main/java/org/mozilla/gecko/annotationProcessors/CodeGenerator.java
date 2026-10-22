/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

package org.mozilla.gecko.annotationProcessors;

import java.util.Collections;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import org.mozilla.gecko.annotationProcessors.classloader.AnnotatableEntity;
import org.mozilla.gecko.annotationProcessors.classloader.ClassWithOptions;
import org.mozilla.gecko.annotationProcessors.model.JMember;
import org.mozilla.gecko.annotationProcessors.model.JType;
import org.mozilla.gecko.annotationProcessors.model.VoidType;
import org.mozilla.gecko.annotationProcessors.utils.Utils;

/** Code generator for JNI bindings from annotated classes. */
public class CodeGenerator {
  private static final List<JType> EMPTY_TYPES = Collections.emptyList();

  // Buffers holding the strings to ultimately be written to the output files.
  private final StringBuilder cpp = new StringBuilder();
  private final StringBuilder header = new StringBuilder();
  private final StringBuilder natives = new StringBuilder();
  private final StringBuilder nativesInits = new StringBuilder();

  private final JType cls;
  private final String clsName;
  private final ClassWithOptions options;
  private AnnotationInfo.CallingThread callingThread = null;
  private int numNativesInits;

  private final HashSet<String> takenMethodNames = new HashSet<String>();

  /**
   * Constructor for CodeGenerator.
   *
   * @param annotatedClass The class with options to generate code for
   */
  public CodeGenerator(ClassWithOptions annotatedClass) {
    this.cls = annotatedClass.wrappedClass;
    this.clsName = annotatedClass.generatedName;
    this.options = annotatedClass;

    final String unqualifiedName = Utils.getUnqualifiedName(clsName);
    header.append(
        Utils.getIfdefHeader(annotatedClass.ifdef)
            + "class "
            + clsName
            + " : public mozilla::jni::ObjectBase<"
            + unqualifiedName
            + ">\n"
            + "{\n"
            + "public:\n"
            + "    static constexpr char name[] =\n"
            + "            \""
            + cls.getName().replace('.', '/')
            + "\";\n"
            + "\n"
            + "    explicit "
            + unqualifiedName
            + "(const Context& ctx) : ObjectBase<"
            + unqualifiedName
            + ">(ctx) {}\n"
            + "\n");

    cpp.append(
        Utils.getIfdefHeader(annotatedClass.ifdef)
            + "constexpr char "
            + clsName
            + "::name[];\n"
            + "\n");

    natives.append(
        Utils.getIfdefHeader(annotatedClass.ifdef)
            + "template<class Impl>\n"
            + "class "
            + clsName
            + "::Natives : "
            + "public mozilla::jni::NativeImpl<"
            + unqualifiedName
            + ", Impl>\n"
            + "{\n"
            + "public:\n");
  }

  private String getTraitsName(String uniqueName, boolean includeScope) {
    return (includeScope ? clsName + "::" : "") + uniqueName + "_t";
  }

  /**
   * Return the C++ type name for this class or any class within the chain of declaring classes, if
   * the target class matches the given type.
   *
   * <p>Return null if the given type does not match any class searched.
   */
  private String getMatchingClassType(final JType type) {
    JType cls = this.cls;
    String clsName = this.clsName;

    while (cls != null) {
      if (type.equals(cls)) {
        return clsName;
      }
      cls = cls.getEnclosingClass();
      clsName = clsName.substring(0, Math.max(0, clsName.lastIndexOf("::")));
    }
    return null;
  }

  private String getNativeParameterType(JType type, AnnotationInfo info) {
    final String clsName = getMatchingClassType(type);
    if (clsName != null) {
      return Utils.getUnqualifiedName(clsName) + "::Param";
    }
    return Utils.getNativeParameterType(type, info);
  }

  private String getNativeReturnType(JType type, AnnotationInfo info) {
    final String clsName = getMatchingClassType(type);
    if (clsName != null) {
      return Utils.getUnqualifiedName(clsName) + "::LocalRef";
    }
    return Utils.getNativeReturnType(type, info);
  }

  private void generateMember(
      AnnotationInfo info, JMember member, String uniqueName, JType type, List<JType> argTypes) {
    // Sanity check.
    if (info.noLiteral
        && !(member.getKind() == JMember.Kind.FIELD && member.isStatic() && member.isFinal())) {
      throw new IllegalStateException(clsName + "::" + uniqueName + " is not a static final field");
    }

    final StringBuilder args = new StringBuilder();
    for (JType argType : argTypes) {
      args.append("\n                " + getNativeParameterType(argType, info) + ",");
    }
    if (args.length() > 0) {
      args.setLength(args.length() - 1);
    }

    header.append(
        "    struct "
            + getTraitsName(uniqueName, /* includeScope */ false)
            + " {\n"
            + "        typedef "
            + Utils.getUnqualifiedName(clsName)
            + " Owner;\n"
            + "        typedef "
            + getNativeReturnType(type, info)
            + " ReturnType;\n"
            + "        typedef "
            + getNativeParameterType(type, info)
            + " SetterType;\n"
            + "        typedef mozilla::jni::Args<"
            + args
            + "> Args;\n"
            + "        static constexpr char name[] = \""
            + Utils.getMemberName(member)
            + "\";\n"
            + "        static constexpr char signature[] =\n"
            + "                \""
            + Utils.getSignature(member)
            + "\";\n"
            + "        static const bool isStatic = "
            + member.isStatic()
            + ";\n"
            + "        static const mozilla::jni::ExceptionMode exceptionMode =\n"
            + "                "
            + info.exceptionMode.nativeValue()
            + ";\n"
            + "        static const mozilla::jni::CallingThread callingThread =\n"
            + "                "
            + info.callingThread.nativeValue()
            + ";\n"
            + "        static const mozilla::jni::DispatchTarget dispatchTarget =\n"
            + "                "
            + info.dispatchTarget.nativeValue()
            + ";\n"
            + "    };\n"
            + "\n");

    cpp.append(
        "constexpr char "
            + getTraitsName(uniqueName, /* includeScope */ true)
            + "::name[];\n"
            + "constexpr char "
            + getTraitsName(uniqueName, /* includeScope */ true)
            + "::signature[];\n"
            + "\n");

    if (this.callingThread == null) {
      this.callingThread = info.callingThread;
    } else if (this.callingThread != info.callingThread) {
      // We have a mix of calling threads, so specify "any" for the whole class.
      this.callingThread = AnnotationInfo.CallingThread.ANY;
    }
  }

  private String getUniqueMethodName(String basename) {
    String newName = basename;
    int index = 1;

    while (takenMethodNames.contains(newName)) {
      newName = basename + (++index);
    }

    takenMethodNames.add(newName);
    return newName;
  }

  /**
   * Generate a method prototype that includes return and argument types, without specifiers
   * (static, const, etc.).
   */
  private String generatePrototype(
      String name,
      List<JType> argTypes,
      JType returnType,
      AnnotationInfo info,
      boolean includeScope,
      boolean includeArgName,
      boolean isConst) {

    final StringBuilder proto = new StringBuilder();
    int argIndex = 0;

    proto.append("auto ");

    if (includeScope) {
      proto.append(clsName).append("::");
    }

    proto.append(name).append('(');

    for (JType argType : argTypes) {
      proto.append(getNativeParameterType(argType, info));
      if (includeArgName) {
        proto.append(" a").append(argIndex++);
      }
      proto.append(", ");
    }

    if (info.exceptionMode == AnnotationInfo.ExceptionMode.NSRESULT && !returnType.is("void")) {
      proto.append(getNativeReturnType(returnType, info)).append('*');
      if (includeArgName) {
        proto.append(" a").append(argIndex++);
      }
      proto.append(", ");
    }

    if (proto.substring(proto.length() - 2).equals(", ")) {
      proto.setLength(proto.length() - 2);
    }

    proto.append(')');

    if (isConst) {
      proto.append(" const");
    }

    if (info.exceptionMode == AnnotationInfo.ExceptionMode.NSRESULT) {
      proto.append(" -> nsresult");
    } else {
      proto.append(" -> ").append(getNativeReturnType(returnType, info));
    }
    return proto.toString();
  }

  /**
   * Generate a method declaration that includes the prototype with specifiers, but without the
   * method body.
   */
  private String generateDeclaration(
      String name, List<JType> argTypes, JType returnType, AnnotationInfo info, boolean isStatic) {

    return (isStatic ? "static " : "")
        + generatePrototype(
            name,
            argTypes,
            returnType,
            info,
            /* includeScope */ false, /* includeArgName */
            false,
            /* isConst */ !isStatic)
        + ';';
  }

  /**
   * Generate a method definition that includes the prototype with specifiers, and with the method
   * body.
   */
  private String generateDefinition(
      String accessorName,
      String name,
      List<JType> argTypes,
      JType returnType,
      AnnotationInfo info,
      boolean isStatic) {

    final StringBuilder def =
        new StringBuilder(
            generatePrototype(
                name,
                argTypes,
                returnType,
                info,
                /* includeScope */ true, /* includeArgName */
                true,
                /* isConst */ !isStatic));
    def.append("\n{\n");

    // Generate code to handle the return value, if needed.
    // We initialize rv to NS_OK instead of NS_ERROR_* because loading NS_OK (0) uses
    // fewer instructions. We are guaranteed to set rv to the correct value later.

    if (info.exceptionMode == AnnotationInfo.ExceptionMode.NSRESULT && returnType.is("void")) {
      def.append("    nsresult rv = NS_OK;\n" + "    ");

    } else if (info.exceptionMode == AnnotationInfo.ExceptionMode.NSRESULT) {
      // Non-void return type
      final String resultArg = "a" + argTypes.size();
      def.append(
          "    MOZ_ASSERT("
              + resultArg
              + ");\n"
              + "    nsresult rv = NS_OK;\n"
              + "    *"
              + resultArg
              + " = ");

    } else {
      def.append("    return ");
    }

    // Generate a call, e.g., Method<Traits>::Call(a0, a1, a2);

    def.append(accessorName)
        .append("(")
        .append(Utils.getUnqualifiedName(clsName) + (isStatic ? "::Context()" : "::mCtx"));

    if (info.exceptionMode == AnnotationInfo.ExceptionMode.NSRESULT) {
      def.append(", &rv");
    } else {
      def.append(", nullptr");
    }

    // Generate the call argument list.
    for (int argIndex = 0; argIndex < argTypes.size(); argIndex++) {
      def.append(", a").append(argIndex);
    }

    def.append(");\n");

    if (info.exceptionMode == AnnotationInfo.ExceptionMode.NSRESULT) {
      def.append("    return rv;\n");
    }

    return def.append("}").toString();
  }

  private static void appendParameterList(
      final StringBuilder builder, final JType genScope, final List<JType> paramTypes) {
    builder.append("(");

    final int maxParamIndex = paramTypes.size() - 1;

    for (int i = 0; i < paramTypes.size(); ++i) {
      builder.append(Utils.getSimplifiedJavaClassName(genScope, paramTypes.get(i)));
      if (i < maxParamIndex) {
        builder.append(", ");
      }
    }

    builder.append(")");
  }

  /**
   * This method generates a comment for C++ headers containing a simplified form of a method's Java
   * signature. This is entirely for informational purposes to assist developers with disambiguating
   * arguments to the native wrappers.
   */
  private static String generateJavaStyleMethodSignatureHint(
      final JMember method, final boolean isStatic) {
    final StringBuilder builder = new StringBuilder("    // ");

    if (isStatic) {
      builder.append("static ");
    }

    final JType declaringClass = method.getDeclaringClass();

    builder
        .append(Utils.getSimplifiedJavaClassName(declaringClass, method.getType()))
        .append(" ")
        .append(method.getName());

    appendParameterList(builder, declaringClass, method.getParameterTypes());

    builder.append("\n");
    return builder.toString();
  }

  /**
   * This method generates a comment for C++ headers containing a simplified form of a
   * constructors's Java signature. This is entirely for informational purposes to assist developers
   * with disambiguating arguments to the native wrappers.
   */
  private static String generateJavaStyleConstructorSignatureHint(final JMember constructor) {
    final StringBuilder builder = new StringBuilder("    // ");

    final JType declaringClass = constructor.getDeclaringClass();

    builder.append(declaringClass.getSimpleName());

    appendParameterList(builder, declaringClass, constructor.getParameterTypes());

    builder.append("\n");
    return builder.toString();
  }

  /**
   * Append the appropriate generated code to the buffers for the method provided.
   *
   * @param annotatedMethod The Java method, plus annotation data.
   */
  public void generateMethod(AnnotatableEntity annotatedMethod) {
    // Unpack the tuple and extract some useful fields from the Method..
    final JMember method = annotatedMethod.getMember();
    if (method.isSynthetic()) {
      return;
    }

    final AnnotationInfo info = annotatedMethod.mAnnotationInfo;
    final String uniqueName = getUniqueMethodName(info.wrapperName);
    final List<JType> argTypes = method.getParameterTypes();
    final JType returnType = method.getType();

    // Sanity check
    if (info.dispatchTarget != AnnotationInfo.DispatchTarget.CURRENT) {
      throw new IllegalStateException(
          "Invalid dispatch target \""
              + info.dispatchTarget.name().toLowerCase(Locale.ROOT)
              + "\" for non-native method "
              + clsName
              + "::"
              + uniqueName);
    }

    generateMember(info, method, uniqueName, returnType, argTypes);

    final boolean isStatic = method.isStatic();

    header.append(generateJavaStyleMethodSignatureHint(method, isStatic));

    header.append(
        "    "
            + generateDeclaration(info.wrapperName, argTypes, returnType, info, isStatic)
            + "\n"
            + "\n");

    cpp.append(
        generateDefinition(
                "mozilla::jni::Method<"
                    + getTraitsName(uniqueName, /* includeScope */ false)
                    + ">::Call",
                info.wrapperName,
                argTypes,
                returnType,
                info,
                isStatic)
            + "\n"
            + "\n");
  }

  /**
   * Append the appropriate generated code to the buffers for the native method provided.
   *
   * @param annotatedMethod The Java native method, plus annotation data.
   */
  public void generateNative(AnnotatableEntity annotatedMethod) {
    // Unpack the tuple and extract some useful fields from the Method..
    final JMember method = annotatedMethod.getMember();
    final AnnotationInfo info = annotatedMethod.mAnnotationInfo;
    final String uniqueName = getUniqueMethodName(info.wrapperName);
    final List<JType> argTypes = method.getParameterTypes();
    final JType returnType = method.getType();

    // Sanity check
    if (info.exceptionMode != AnnotationInfo.ExceptionMode.ABORT
        && info.exceptionMode != AnnotationInfo.ExceptionMode.IGNORE) {
      throw new IllegalStateException(
          "Invalid exception mode \""
              + info.exceptionMode.name().toLowerCase(Locale.ROOT)
              + "\" for native method "
              + clsName
              + "::"
              + uniqueName);
    }
    if (info.dispatchTarget != AnnotationInfo.DispatchTarget.CURRENT && !returnType.is("void")) {
      throw new IllegalStateException(
          "Must return void when not dispatching to current thread for native method "
              + clsName
              + "::"
              + uniqueName);
    }

    generateNativeSignatureHint(info, method, uniqueName, returnType, argTypes);
    generateMember(info, method, uniqueName, returnType, argTypes);

    final String traits = getTraitsName(uniqueName, /* includeScope */ true);

    if (nativesInits.length() > 0) {
      nativesInits.append(',');
    }

    nativesInits.append(
        "\n"
            + "\n"
            + "    mozilla::jni::MakeNativeMethod<"
            + traits
            + ">(\n"
            + "            mozilla::jni::NativeStub<"
            + traits
            + ", Impl>\n"
            + "            ::template Wrap<&Impl::"
            + info.wrapperName
            + ">)");
    numNativesInits++;
  }

  private void generateNativeSignatureHint(
      AnnotationInfo info,
      JMember member,
      String uniqueName,
      JType returnType,
      List<JType> argTypes) {
    final StringBuilder hint =
        new StringBuilder("    // Suggested header signature for native method:\n    // ");

    if (member.isStatic()) {
      hint.append("static ");
    }

    hint.append(Utils.getNativeReturnTypeHint(returnType, info))
        .append(" ")
        .append(uniqueName)
        .append("(");

    final int maxParamIndex = argTypes.size() - 1;

    for (int i = 0; i < argTypes.size(); ++i) {
      hint.append(Utils.getNativeParameterTypeHint(argTypes.get(i), info));
      if (i < maxParamIndex) {
        hint.append(", ");
      }
    }

    hint.append(");\n");

    header.append(hint.toString());
  }

  private String getLiteral(Object val, AnnotationInfo info) {
    final Class<?> type = val.getClass();

    if (type.equals(char.class) || type.equals(Character.class)) {
      final char c = (char) val;
      if (c >= 0x20 && c < 0x7F) {
        return "'" + c + '\'';
      }
      return "u'\\u" + Integer.toHexString(0x10000 | (int) c).substring(1) + '\'';

    } else if (type.equals(CharSequence.class) || type.equals(String.class)) {
      final CharSequence str = (CharSequence) val;
      final StringBuilder out = new StringBuilder("u\"");
      for (int i = 0; i < str.length(); i++) {
        final char c = str.charAt(i);
        if (c >= 0x20 && c < 0x7F) {
          out.append(c);
        } else {
          out.append("\\u").append(Integer.toHexString(0x10000 | (int) c).substring(1));
        }
      }
      return out.append('"').toString();
    }

    return String.valueOf(val);
  }

  /**
   * Generates code for an annotated field.
   *
   * @param annotatedField The annotated field to generate code for
   */
  public void generateField(AnnotatableEntity annotatedField) {
    final JMember field = annotatedField.getMember();
    final AnnotationInfo info = annotatedField.mAnnotationInfo;
    final String uniqueName = info.wrapperName;
    final JType type = field.getType();

    // Handle various cases where we don't care about the field.
    if (field.isSynthetic()
        || field.getName().equals("$VALUES")
        || field.getName().equals("CREATOR")) {
      return;
    }

    // Sanity check
    if (info.dispatchTarget != AnnotationInfo.DispatchTarget.CURRENT) {
      throw new IllegalStateException(
          "Invalid dispatch target \""
              + info.dispatchTarget.name().toLowerCase(Locale.ROOT)
              + "\" for field "
              + clsName
              + "::"
              + uniqueName);
    }

    final boolean isStatic = field.isStatic();
    final boolean isFinal = field.isFinal();

    if (!info.noLiteral
        && isStatic
        && isFinal
        && (type.isPrimitive() || type.is("java.lang.String"))) {
      final Object val = field.getConstantValue();

      if (val != null && type.isPrimitive()) {
        // For static final primitive fields, we can use a "static constexpr" declaration.
        header.append(
            "    static constexpr "
                + Utils.getNativeReturnType(type, info)
                + ' '
                + info.wrapperName
                + " = "
                + getLiteral(val, info)
                + ";\n"
                + "\n");
        return;

      } else if (val != null && type.is("java.lang.String")) {
        final String nativeType = "char16_t";

        header.append("    static const " + nativeType + ' ' + info.wrapperName + "[];\n" + "\n");

        cpp.append(
            "const "
                + nativeType
                + ' '
                + clsName
                + "::"
                + info.wrapperName
                + "[] = "
                + getLiteral(val, info)
                + ";\n"
                + "\n");
        return;
      }

      // Fall back to using accessors if we encounter an exception.
    }

    generateMember(info, field, uniqueName, type, EMPTY_TYPES);

    final List<JType> getterArgs = EMPTY_TYPES;

    header.append(
        "    "
            + generateDeclaration(info.wrapperName, getterArgs, type, info, isStatic)
            + "\n"
            + "\n");

    cpp.append(
        generateDefinition(
                "mozilla::jni::Field<"
                    + getTraitsName(uniqueName, /* includeScope */ false)
                    + ">::Get",
                info.wrapperName,
                getterArgs,
                type,
                info,
                isStatic)
            + "\n"
            + "\n");

    if (isFinal) {
      return;
    }

    final List<JType> setterArgs = Collections.singletonList(type);

    header.append(
        "    "
            + generateDeclaration(info.wrapperName, setterArgs, VoidType.INSTANCE, info, isStatic)
            + "\n"
            + "\n");

    cpp.append(
        generateDefinition(
                "mozilla::jni::Field<"
                    + getTraitsName(uniqueName, /* includeScope */ false)
                    + ">::Set",
                info.wrapperName,
                setterArgs,
                VoidType.INSTANCE,
                info,
                isStatic)
            + "\n"
            + "\n");
  }

  /**
   * Generates code for an annotated constructor.
   *
   * @param annotatedConstructor The annotated constructor to generate code for
   */
  public void generateConstructor(AnnotatableEntity annotatedConstructor) {
    // Unpack the tuple and extract some useful fields from the Method..
    final JMember method = annotatedConstructor.getMember();
    if (method.isSynthetic()) {
      return;
    }

    final AnnotationInfo info = annotatedConstructor.mAnnotationInfo;
    final String wrapperName = info.wrapperName.equals("<init>") ? "New" : info.wrapperName;
    final String uniqueName = getUniqueMethodName(wrapperName);
    final List<JType> argTypes = method.getParameterTypes();
    final JType returnType = cls;

    // Sanity check
    if (info.dispatchTarget != AnnotationInfo.DispatchTarget.CURRENT) {
      throw new IllegalStateException(
          "Invalid dispatch target \""
              + info.dispatchTarget.name().toLowerCase(Locale.ROOT)
              + "\" for constructor "
              + clsName
              + "::"
              + uniqueName);
    }

    generateMember(info, method, uniqueName, returnType, argTypes);

    header.append(generateJavaStyleConstructorSignatureHint(method));

    header.append(
        "    "
            + generateDeclaration(wrapperName, argTypes, returnType, info, /* isStatic */ true)
            + "\n"
            + "\n");

    cpp.append(
        generateDefinition(
                "mozilla::jni::Constructor<"
                    + getTraitsName(uniqueName, /* includeScope */ false)
                    + ">::Call",
                wrapperName,
                argTypes,
                returnType,
                info, /* isStatic */
                true)
            + "\n"
            + "\n");
  }

  /**
   * Generates code for inner classes.
   *
   * @param classes The array of inner classes to generate code for
   */
  public void generateClasses(final ClassWithOptions[] classes) {
    if (classes.length == 0) {
      return;
    }

    for (final ClassWithOptions cls : classes) {
      // Extract "Inner" from "Outer::Inner".
      header.append("    class " + Utils.getUnqualifiedName(cls.generatedName) + ";\n");
    }
    header.append('\n');
  }

  /**
   * Get the finalised bytes to go into the generated wrappers file.
   *
   * @return The bytes to be written to the wrappers file.
   */
  public String getWrapperFileContents() {
    cpp.append(Utils.getIfdefFooter(options.ifdef));
    return cpp.toString();
  }

  private boolean haveNatives() {
    return nativesInits.length() > 0 || Utils.isJNIObject(cls);
  }

  /**
   * Get the finalised bytes to go into the generated header file.
   *
   * @return The bytes to be written to the header file.
   */
  public String getHeaderFileContents() {
    if (this.callingThread == null) {
      this.callingThread = AnnotationInfo.CallingThread.ANY;
    }

    header.append(
        "    static const mozilla::jni::CallingThread callingThread =\n"
            + "            "
            + this.callingThread.nativeValue()
            + ";\n"
            + "\n");

    if (haveNatives()) {
      header.append("    template<class Impl> class Natives;\n");
    }
    header.append("};\n" + "\n" + Utils.getIfdefFooter(options.ifdef));
    return header.toString();
  }

  /**
   * Get the finalised bytes to go into the generated natives header file.
   *
   * @return The bytes to be written to the header file.
   */
  public String getNativesFileContents() {
    if (!haveNatives()) {
      return "";
    }
    natives.append(
        "    static const JNINativeMethod methods["
            + numNativesInits
            + "];\n"
            + "};\n"
            + "\n"
            + "template<class Impl>\n"
            + "MOZ_GLOBINIT const JNINativeMethod "
            + clsName
            + "::Natives<Impl>::methods[] = {"
            + nativesInits
            + '\n'
            + "};\n"
            + "\n"
            + Utils.getIfdefFooter(options.ifdef));
    return natives.toString();
  }
}
