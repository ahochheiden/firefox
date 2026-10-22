/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

package org.mozilla.gecko.annotationProcessors.model;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import javax.annotation.processing.ProcessingEnvironment;
import javax.lang.model.element.AnnotationMirror;
import javax.lang.model.element.AnnotationValue;
import javax.lang.model.element.Element;
import javax.lang.model.element.ElementKind;
import javax.lang.model.element.ExecutableElement;
import javax.lang.model.element.TypeElement;
import javax.lang.model.element.VariableElement;
import javax.lang.model.type.ArrayType;
import javax.lang.model.type.DeclaredType;
import javax.lang.model.type.TypeKind;
import javax.lang.model.type.TypeMirror;

public final class JavacType implements JType {
  static final String WRAP_FOR_JNI = "org.mozilla.gecko.annotation.WrapForJNI";
  static final String BUILD_FLAG = "org.mozilla.gecko.annotation.BuildFlag";

  final ProcessingEnvironment mEnv;
  private final TypeMirror mType;

  private JavacType(ProcessingEnvironment env, TypeMirror type) {
    mEnv = env;
    mType = type;
  }

  public static JavacType of(ProcessingEnvironment env, TypeMirror type, Object where) {
    final TypeMirror erased =
        type.getKind().isPrimitive() || type.getKind() == TypeKind.VOID
            ? type
            : env.getTypeUtils().erasure(type);
    if (erased.getKind() == TypeKind.ERROR) {
      throw new IllegalStateException("Unresolved type " + type + " in " + where);
    }
    return new JavacType(env, erased);
  }

  public static JavacType of(ProcessingEnvironment env, TypeElement element) {
    return of(env, element.asType(), element);
  }

  private TypeElement element() {
    return mType.getKind() == TypeKind.DECLARED
        ? (TypeElement) ((DeclaredType) mType).asElement()
        : null;
  }

  @Override
  public String getName() {
    switch (mType.getKind()) {
      case ARRAY:
        {
          final JType component = getComponentType();
          if (component.isPrimitive()) {
            return "[" + primitiveDescriptor(component.getName());
          }
          if (component.isArray()) {
            return "[" + component.getName();
          }
          return "[L" + component.getName() + ";";
        }
      case DECLARED:
        return mEnv.getElementUtils().getBinaryName(element()).toString();
      default:
        return mType.getKind().name().toLowerCase(java.util.Locale.ROOT);
    }
  }

  private static String primitiveDescriptor(String name) {
    switch (name) {
      case "boolean":
        return "Z";
      case "byte":
        return "B";
      case "char":
        return "C";
      case "short":
        return "S";
      case "int":
        return "I";
      case "long":
        return "J";
      case "float":
        return "F";
      case "double":
        return "D";
      default:
        throw new IllegalArgumentException(name);
    }
  }

  @Override
  public String getSimpleName() {
    if (isArray()) {
      return getComponentType().getSimpleName() + "[]";
    }
    if (mType.getKind() == TypeKind.DECLARED) {
      return element().getSimpleName().toString();
    }
    return getName();
  }

  @Override
  public boolean isPrimitive() {
    return mType.getKind().isPrimitive() || mType.getKind() == TypeKind.VOID;
  }

  @Override
  public boolean isArray() {
    return mType.getKind() == TypeKind.ARRAY;
  }

  @Override
  public JType getComponentType() {
    return isArray() ? of(mEnv, ((ArrayType) mType).getComponentType(), mType) : null;
  }

  @Override
  public boolean isInterface() {
    final TypeElement e = element();
    return e != null
        && (e.getKind() == ElementKind.INTERFACE || e.getKind() == ElementKind.ANNOTATION_TYPE);
  }

  @Override
  public boolean isEnum() {
    final TypeElement e = element();
    return e != null && e.getKind() == ElementKind.ENUM;
  }

  @Override
  public JType getEnclosingClass() {
    final TypeElement e = element();
    if (e == null) {
      return null;
    }
    final Element enclosing = e.getEnclosingElement();
    return enclosing instanceof TypeElement ? of(mEnv, (TypeElement) enclosing) : null;
  }

  @Override
  public JType getSuperclass() {
    final TypeElement e = element();
    if (e == null || e.getKind() == ElementKind.INTERFACE) {
      return null;
    }
    final TypeMirror sup = e.getSuperclass();
    return sup.getKind() == TypeKind.NONE ? null : of(mEnv, sup, e);
  }

  @Override
  public List<JMember> getDeclaredMembers() {
    final List<JMember> out = new ArrayList<>();
    for (Element member : element().getEnclosedElements()) {
      switch (member.getKind()) {
        case METHOD:
        case CONSTRUCTOR:
          out.add(new JavacMember(this, (ExecutableElement) member));
          break;
        case FIELD:
        case ENUM_CONSTANT:
          out.add(new JavacMember(this, (VariableElement) member));
          break;
        default:
          break;
      }
    }
    out.addAll(JavacMember.bridges(this, element(), out));
    return out;
  }

  @Override
  public List<JType> getDeclaredClasses() {
    final List<JType> out = new ArrayList<>();
    for (Element member : element().getEnclosedElements()) {
      if (member instanceof TypeElement) {
        out.add(of(mEnv, (TypeElement) member));
      }
    }
    return out;
  }

  @Override
  public WrapInfo getWrapInfo() {
    return readWrapInfo(mEnv, element());
  }

  @Override
  public String getBuildFlag() {
    final AnnotationMirror mirror = find(element(), BUILD_FLAG);
    if (mirror == null) {
      return "";
    }
    return (String) values(mEnv, mirror).get("value");
  }

  static AnnotationMirror find(Element element, String name) {
    for (AnnotationMirror m : element.getAnnotationMirrors()) {
      final TypeElement type = (TypeElement) m.getAnnotationType().asElement();
      if (type.getQualifiedName().contentEquals(name)) {
        return m;
      }
    }
    return null;
  }

  static Map<String, Object> values(ProcessingEnvironment env, AnnotationMirror mirror) {
    final Map<String, Object> out = new java.util.HashMap<>();
    for (Map.Entry<? extends ExecutableElement, ? extends AnnotationValue> e :
        env.getElementUtils().getElementValuesWithDefaults(mirror).entrySet()) {
      out.put(e.getKey().getSimpleName().toString(), e.getValue().getValue());
    }
    return out;
  }

  static WrapInfo readWrapInfo(ProcessingEnvironment env, Element element) {
    final AnnotationMirror mirror = find(element, WRAP_FOR_JNI);
    if (mirror == null) {
      return null;
    }
    final Map<String, Object> v = values(env, mirror);
    return new WrapInfo(
        (Boolean) v.get("skip"),
        (String) v.get("stubName"),
        (String) v.get("exceptionMode"),
        (String) v.get("calledFrom"),
        (String) v.get("dispatchTo"),
        (Boolean) v.get("noLiteral"));
  }

  @Override
  public boolean equals(Object other) {
    return other instanceof JType && ((JType) other).getName().equals(getName());
  }

  @Override
  public int hashCode() {
    return getName().hashCode();
  }

  @Override
  public String toString() {
    return getName();
  }
}
