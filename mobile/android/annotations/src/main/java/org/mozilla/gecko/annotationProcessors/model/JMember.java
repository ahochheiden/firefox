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

public final class JMember {
  public enum Kind {
    METHOD,
    CONSTRUCTOR,
    FIELD
  }

  private final JType mOwner;
  private final Element mElement;

  JMember(JType owner, Element element) {
    mOwner = owner;
    mElement = element;
  }

  private String where() {
    return mOwner.getName() + "." + mElement.getSimpleName();
  }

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

  public String getName() {
    return mElement.getSimpleName().toString();
  }

  public JType getDeclaringClass() {
    return mOwner;
  }

  public List<JType> getParameterTypes() {
    final List<JType> out = new ArrayList<>();
    if (!(mElement instanceof ExecutableElement)) {
      return out;
    }
    if (mElement.getKind() == ElementKind.CONSTRUCTOR) {
      final TypeElement cls = (TypeElement) mElement.getEnclosingElement();
      if (cls.getKind() == ElementKind.ENUM) {
        out.add(mOwner.of(mOwner.mElements.getTypeElement("java.lang.String")));
        out.add(mOwner.of(mOwner.mTypes.getPrimitiveType(TypeKind.INT), where()));
      } else if (cls.getNestingKind() == NestingKind.MEMBER
          && cls.getKind() == ElementKind.CLASS
          && !cls.getModifiers().contains(Modifier.STATIC)) {
        out.add(mOwner.of((TypeElement) cls.getEnclosingElement()));
      }
    }
    for (VariableElement p : ((ExecutableElement) mElement).getParameters()) {
      out.add(mOwner.of(p.asType(), where()));
    }
    return out;
  }

  public JType getType() {
    switch (mElement.getKind()) {
      case METHOD:
        return mOwner.of(((ExecutableElement) mElement).getReturnType(), where());
      case CONSTRUCTOR:
        return mOwner.voidType();
      default:
        return mOwner.of(mElement.asType(), where());
    }
  }

  public boolean isStatic() {
    return mElement.getModifiers().contains(Modifier.STATIC);
  }

  public boolean isFinal() {
    return mElement.getModifiers().contains(Modifier.FINAL);
  }

  public boolean isPublic() {
    return mElement.getModifiers().contains(Modifier.PUBLIC);
  }

  public boolean isNative() {
    return mElement.getModifiers().contains(Modifier.NATIVE);
  }

  public Object getConstantValue() {
    return mElement instanceof VariableElement
        ? ((VariableElement) mElement).getConstantValue()
        : null;
  }

  public WrapInfo getWrapInfo() {
    return JType.readWrapInfo(mOwner.mElements, mElement);
  }
}
