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

  JavacMember(JavacType owner, Element element) {
    mOwner = owner;
    mElement = element;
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
    for (VariableElement p : ((ExecutableElement) mElement).getParameters()) {
      out.add(JavacType.of(mOwner.mEnv, p.asType(), where()));
    }
    return out;
  }

  @Override
  public JType getType() {
    switch (mElement.getKind()) {
      case METHOD:
        return JavacType.of(mOwner.mEnv, ((ExecutableElement) mElement).getReturnType(), where());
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
    return mElement.getModifiers().contains(Modifier.NATIVE);
  }

  @Override
  public boolean isSynthetic() {
    return false;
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
