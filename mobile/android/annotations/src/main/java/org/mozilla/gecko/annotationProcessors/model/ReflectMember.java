/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

package org.mozilla.gecko.annotationProcessors.model;

import java.lang.reflect.AnnotatedElement;
import java.lang.reflect.Constructor;
import java.lang.reflect.Field;
import java.lang.reflect.Member;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.util.ArrayList;
import java.util.List;

public final class ReflectMember implements JMember {
  private final Member mMember;

  private ReflectMember(Member member) {
    mMember = member;
  }

  public static ReflectMember of(Member member) {
    return new ReflectMember(member);
  }

  public Member unwrap() {
    return mMember;
  }

  @Override
  public Kind getKind() {
    if (mMember instanceof Method) {
      return Kind.METHOD;
    }
    if (mMember instanceof Field) {
      return Kind.FIELD;
    }
    return Kind.CONSTRUCTOR;
  }

  @Override
  public String getName() {
    return mMember.getName();
  }

  @Override
  public JType getDeclaringClass() {
    return ReflectType.of(mMember.getDeclaringClass());
  }

  @Override
  public List<JType> getParameterTypes() {
    final Class<?>[] params;
    if (mMember instanceof Method) {
      params = ((Method) mMember).getParameterTypes();
    } else if (mMember instanceof Constructor) {
      params = ((Constructor<?>) mMember).getParameterTypes();
    } else {
      params = new Class<?>[0];
    }
    final List<JType> out = new ArrayList<>();
    for (Class<?> c : params) {
      out.add(ReflectType.of(c));
    }
    return out;
  }

  @Override
  public JType getType() {
    if (mMember instanceof Method) {
      return ReflectType.of(((Method) mMember).getReturnType());
    }
    if (mMember instanceof Field) {
      return ReflectType.of(((Field) mMember).getType());
    }
    return ReflectType.of(void.class);
  }

  @Override
  public boolean isStatic() {
    return Modifier.isStatic(mMember.getModifiers());
  }

  @Override
  public boolean isFinal() {
    return Modifier.isFinal(mMember.getModifiers());
  }

  @Override
  public boolean isPublic() {
    return Modifier.isPublic(mMember.getModifiers());
  }

  @Override
  public boolean isNative() {
    return Modifier.isNative(mMember.getModifiers());
  }

  @Override
  public boolean isSynthetic() {
    return mMember.isSynthetic();
  }

  @Override
  public Object getConstantValue() {
    if (!(mMember instanceof Field)) {
      return null;
    }
    final Field field = (Field) mMember;
    try {
      field.setAccessible(true);
      return field.get(null);
    } catch (final IllegalAccessException e) {
      return null;
    }
  }

  @Override
  public WrapInfo getWrapInfo() {
    return ReflectType.readWrapInfo((AnnotatedElement) mMember);
  }
}
