/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

package org.mozilla.gecko.annotationProcessors.model;

import java.util.ArrayList;
import java.util.List;
import javax.lang.model.element.Element;
import javax.lang.model.element.ElementKind;
import javax.lang.model.element.ExecutableElement;
import javax.lang.model.element.Modifier;
import javax.lang.model.element.NestingKind;
import javax.lang.model.element.TypeElement;
import javax.lang.model.element.VariableElement;
import javax.lang.model.type.TypeKind;

public final class JavacMember implements JMember {
  private final JavacType mOwner;
  private final Element mElement;
  private final ExecutableElement mBridgeOf;

  JavacMember(JavacType owner, Element element) {
    this(owner, element, null);
  }

  private JavacMember(JavacType owner, Element element, ExecutableElement bridgeOf) {
    mOwner = owner;
    mElement = element;
    mBridgeOf = bridgeOf;
  }

  static List<JMember> bridges(JavacType owner, TypeElement cls, List<JMember> declared) {
    final javax.lang.model.util.Elements elements = owner.mEnv.getElementUtils();
    final boolean wrapAll = owner.getWrapInfo() != null && cls.getKind() != ElementKind.ENUM;
    final java.util.Set<String> seen = new java.util.HashSet<>();
    for (JMember m : declared) {
      if (m.getKind() == Kind.METHOD) {
        try {
          seen.add(
              m.getName() + org.mozilla.gecko.annotationProcessors.utils.Utils.getSignature(m));
        } catch (IllegalStateException e) {
        }
      }
    }
    final List<JMember> out = new ArrayList<>();
    final List<TypeElement> supers = new ArrayList<>();
    collectSupertypes(owner, cls, supers, new java.util.HashSet<>());
    for (JMember m : declared) {
      if (m.getKind() != Kind.METHOD || m.isStatic()) {
        continue;
      }
      if (!wrapAll && m.getWrapInfo() == null) {
        continue;
      }
      final ExecutableElement method = (ExecutableElement) ((JavacMember) m).mElement;
      if (method.getModifiers().contains(Modifier.PRIVATE)) {
        continue;
      }
      for (TypeElement sup : supers) {
        for (Element e : sup.getEnclosedElements()) {
          if (e.getKind() != ElementKind.METHOD
              || !e.getSimpleName().equals(method.getSimpleName())) {
            continue;
          }
          final ExecutableElement overridden = (ExecutableElement) e;
          if (!elements.overrides(method, overridden, cls)) {
            continue;
          }
          final JavacMember bridge = new JavacMember(owner, method, overridden);
          final String key =
              bridge.getName()
                  + org.mozilla.gecko.annotationProcessors.utils.Utils.getSignature(bridge);
          if (seen.add(key)) {
            out.add(bridge);
          }
        }
      }
    }
    return out;
  }

  private static void collectSupertypes(
      JavacType owner, TypeElement cls, List<TypeElement> out, java.util.Set<String> visited) {
    for (javax.lang.model.type.TypeMirror t :
        owner.mEnv.getTypeUtils().directSupertypes(cls.asType())) {
      if (t.getKind() != TypeKind.DECLARED) {
        continue;
      }
      final TypeElement e = (TypeElement) ((javax.lang.model.type.DeclaredType) t).asElement();
      if (visited.add(e.getQualifiedName().toString())) {
        out.add(e);
        collectSupertypes(owner, e, out, visited);
      }
    }
  }

  private String where() {
    return mOwner.getName() + "." + mElement.getSimpleName();
  }

  @Override
  public Kind getKind() {
    switch (mElement.getKind()) {
      case METHOD:
        return Kind.METHOD;
      case CONSTRUCTOR:
        return Kind.CONSTRUCTOR;
      default:
        return Kind.FIELD;
    }
  }

  @Override
  public String getName() {
    return mElement.getSimpleName().toString();
  }

  @Override
  public JType getDeclaringClass() {
    return mOwner;
  }

  @Override
  public List<JType> getParameterTypes() {
    final List<JType> out = new ArrayList<>();
    if (!(mElement instanceof ExecutableElement)) {
      return out;
    }
    if (mElement.getKind() == ElementKind.CONSTRUCTOR) {
      final TypeElement cls = (TypeElement) mElement.getEnclosingElement();
      if (cls.getKind() == ElementKind.ENUM) {
        out.add(
            JavacType.of(
                mOwner.mEnv, mOwner.mEnv.getElementUtils().getTypeElement("java.lang.String")));
        out.add(
            JavacType.of(
                mOwner.mEnv, mOwner.mEnv.getTypeUtils().getPrimitiveType(TypeKind.INT), where()));
      } else if (cls.getNestingKind() == NestingKind.MEMBER
          && cls.getKind() == ElementKind.CLASS
          && !cls.getModifiers().contains(Modifier.STATIC)) {
        out.add(JavacType.of(mOwner.mEnv, (TypeElement) cls.getEnclosingElement()));
      }
    }
    final ExecutableElement source = mBridgeOf != null ? mBridgeOf : (ExecutableElement) mElement;
    for (VariableElement p : source.getParameters()) {
      out.add(JavacType.of(mOwner.mEnv, p.asType(), where()));
    }
    return out;
  }

  @Override
  public JType getType() {
    switch (mElement.getKind()) {
      case METHOD:
        return JavacType.of(
            mOwner.mEnv,
            (mBridgeOf != null ? mBridgeOf : (ExecutableElement) mElement).getReturnType(),
            where());
      case CONSTRUCTOR:
        return JavacType.of(
            mOwner.mEnv, mOwner.mEnv.getTypeUtils().getNoType(TypeKind.VOID), where());
      default:
        return JavacType.of(mOwner.mEnv, mElement.asType(), where());
    }
  }

  @Override
  public boolean isStatic() {
    return mElement.getModifiers().contains(Modifier.STATIC);
  }

  @Override
  public boolean isFinal() {
    return mElement.getModifiers().contains(Modifier.FINAL);
  }

  @Override
  public boolean isPublic() {
    return mElement.getModifiers().contains(Modifier.PUBLIC);
  }

  @Override
  public boolean isNative() {
    return mBridgeOf == null && mElement.getModifiers().contains(Modifier.NATIVE);
  }

  @Override
  public boolean isSynthetic() {
    return mBridgeOf != null;
  }

  @Override
  public Object getConstantValue() {
    return mElement instanceof VariableElement
        ? ((VariableElement) mElement).getConstantValue()
        : null;
  }

  @Override
  public WrapInfo getWrapInfo() {
    return JavacType.readWrapInfo(mOwner.mEnv, mElement);
  }
}
