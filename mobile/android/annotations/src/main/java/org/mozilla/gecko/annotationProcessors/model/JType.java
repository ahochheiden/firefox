/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

package org.mozilla.gecko.annotationProcessors.model;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import javax.lang.model.element.AnnotationMirror;
import javax.lang.model.element.AnnotationValue;
import javax.lang.model.element.Element;
import javax.lang.model.element.ElementKind;
import javax.lang.model.element.ExecutableElement;
import javax.lang.model.element.TypeElement;
import javax.lang.model.type.ArrayType;
import javax.lang.model.type.DeclaredType;
import javax.lang.model.type.TypeKind;
import javax.lang.model.type.TypeMirror;
import javax.lang.model.util.Elements;
import javax.lang.model.util.Types;

public final class JType {
  static final String WRAP_FOR_JNI = "org.mozilla.gecko.annotation.WrapForJNI";
  static final String BUILD_FLAG = "org.mozilla.gecko.annotation.BuildFlag";

  final Elements mElements;
  final Types mTypes;
  private final TypeMirror mType;

  private JType(Elements elements, Types types, TypeMirror type) {
    mElements = elements;
    mTypes = types;
    mType = type;
  }

  public static JType of(Elements elements, Types types, TypeMirror type, Object where) {
    final TypeMirror erased =
        type.getKind().isPrimitive() || type.getKind() == TypeKind.VOID
            ? type
            : types.erasure(type);
    if (erased.getKind() == TypeKind.ERROR) {
      throw new IllegalStateException("Unresolved type " + type + " in " + where);
    }
    return new JType(elements, types, erased);
  }

  public static JType of(Elements elements, Types types, TypeElement element) {
    return of(elements, types, element.asType(), element);
  }

  JType of(TypeMirror type, Object where) {
    return of(mElements, mTypes, type, where);
  }

  JType of(TypeElement element) {
    return of(mElements, mTypes, element);
  }

  public JType voidType() {
    return of(mTypes.getNoType(TypeKind.VOID), "void");
  }

  private TypeElement element() {
    return mType.getKind() == TypeKind.DECLARED
        ? (TypeElement) ((DeclaredType) mType).asElement()
        : null;
  }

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
        return mElements.getBinaryName(element()).toString();
      default:
        return mType.getKind().name().toLowerCase(Locale.ROOT);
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

  public String getSimpleName() {
    if (isArray()) {
      return getComponentType().getSimpleName() + "[]";
    }
    if (mType.getKind() == TypeKind.DECLARED) {
      return element().getSimpleName().toString();
    }
    return getName();
  }

  public boolean is(String name) {
    return getName().equals(name);
  }

  public boolean isPrimitive() {
    return mType.getKind().isPrimitive() || mType.getKind() == TypeKind.VOID;
  }

  public boolean isArray() {
    return mType.getKind() == TypeKind.ARRAY;
  }

  public JType getComponentType() {
    return isArray() ? of(((ArrayType) mType).getComponentType(), mType) : null;
  }

  public boolean isInterface() {
    final TypeElement e = element();
    return e != null
        && (e.getKind() == ElementKind.INTERFACE || e.getKind() == ElementKind.ANNOTATION_TYPE);
  }

  public boolean isEnum() {
    final TypeElement e = element();
    return e != null && e.getKind() == ElementKind.ENUM;
  }

  public JType getEnclosingClass() {
    final TypeElement e = element();
    if (e == null) {
      return null;
    }
    final Element enclosing = e.getEnclosingElement();
    return enclosing instanceof TypeElement ? of((TypeElement) enclosing) : null;
  }

  public JType getSuperclass() {
    final TypeElement e = element();
    if (e == null || e.getKind() == ElementKind.INTERFACE) {
      return null;
    }
    final TypeMirror sup = e.getSuperclass();
    return sup.getKind() == TypeKind.NONE ? null : of(sup, e);
  }

  public List<JType> getInterfaces() {
    final List<JType> out = new ArrayList<>();
    final TypeElement e = element();
    if (e != null) {
      for (TypeMirror i : e.getInterfaces()) {
        out.add(of(i, e));
      }
    }
    return out;
  }

  public List<JMember> getDeclaredMembers() {
    return members(element().getEnclosedElements());
  }

  public List<JMember> getAllMembers() {
    return members(mElements.getAllMembers(element()));
  }

  private List<JMember> members(List<? extends Element> elements) {
    final List<JMember> out = new ArrayList<>();
    for (Element member : elements) {
      switch (member.getKind()) {
        case METHOD:
        case CONSTRUCTOR:
        case FIELD:
        case ENUM_CONSTANT:
          out.add(new JMember(of((TypeElement) member.getEnclosingElement()), member));
          break;
        default:
          break;
      }
    }
    return out;
  }

  public List<JType> getDeclaredClasses() {
    final List<JType> out = new ArrayList<>();
    for (Element member : element().getEnclosedElements()) {
      if (member instanceof TypeElement) {
        out.add(of((TypeElement) member));
      }
    }
    return out;
  }

  public WrapInfo getWrapInfo() {
    return readWrapInfo(mElements, element());
  }

  public String getBuildFlag() {
    final AnnotationMirror mirror = find(element(), BUILD_FLAG);
    if (mirror == null) {
      return "";
    }
    return (String) values(mElements, mirror).get("value");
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

  static Map<String, Object> values(Elements elements, AnnotationMirror mirror) {
    final Map<String, Object> out = new java.util.HashMap<>();
    for (Map.Entry<? extends ExecutableElement, ? extends AnnotationValue> e :
        elements.getElementValuesWithDefaults(mirror).entrySet()) {
      out.put(e.getKey().getSimpleName().toString(), e.getValue().getValue());
    }
    return out;
  }

  static WrapInfo readWrapInfo(Elements elements, Element element) {
    final AnnotationMirror mirror = find(element, WRAP_FOR_JNI);
    if (mirror == null) {
      return null;
    }
    final Map<String, Object> v = values(elements, mirror);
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
