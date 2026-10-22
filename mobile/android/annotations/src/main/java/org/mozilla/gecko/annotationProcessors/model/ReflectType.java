/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

package org.mozilla.gecko.annotationProcessors.model;

import java.lang.annotation.Annotation;
import java.lang.reflect.AnnotatedElement;
import java.lang.reflect.Member;
import java.lang.reflect.Method;
import java.util.ArrayList;
import java.util.List;

public final class ReflectType implements JType {
  private final Class<?> mClass;

  private ReflectType(Class<?> cls) {
    mClass = cls;
  }

  public static ReflectType of(Class<?> cls) {
    return cls == null ? null : new ReflectType(cls);
  }

  public Class<?> unwrap() {
    return mClass;
  }

  @Override
  public String getName() {
    return mClass.getName();
  }

  @Override
  public String getSimpleName() {
    return mClass.getSimpleName();
  }

  @Override
  public boolean isPrimitive() {
    return mClass.isPrimitive();
  }

  @Override
  public boolean isArray() {
    return mClass.isArray();
  }

  @Override
  public JType getComponentType() {
    return of(mClass.getComponentType());
  }

  @Override
  public boolean isInterface() {
    return mClass.isInterface();
  }

  @Override
  public boolean isEnum() {
    return mClass.isEnum();
  }

  @Override
  public JType getEnclosingClass() {
    return of(mClass.getEnclosingClass());
  }

  @Override
  public JType getSuperclass() {
    return of(mClass.getSuperclass());
  }

  @Override
  public List<JMember> getDeclaredMembers() {
    final List<JMember> out = new ArrayList<>();
    for (Member m : mClass.getDeclaredMethods()) {
      out.add(ReflectMember.of(m));
    }
    for (Member m : mClass.getDeclaredFields()) {
      out.add(ReflectMember.of(m));
    }
    for (Member m : mClass.getDeclaredConstructors()) {
      out.add(ReflectMember.of(m));
    }
    return out;
  }

  @Override
  public List<JType> getDeclaredClasses() {
    final List<JType> out = new ArrayList<>();
    for (Class<?> c : mClass.getDeclaredClasses()) {
      out.add(of(c));
    }
    return out;
  }

  @Override
  public WrapInfo getWrapInfo() {
    return readWrapInfo(mClass);
  }

  @Override
  public String getBuildFlag() {
    for (final Annotation annotation : mClass.getDeclaredAnnotations()) {
      final Class<? extends Annotation> type = annotation.annotationType();
      if (type.getName().equals("org.mozilla.gecko.annotation.BuildFlag")) {
        return (String) invoke(annotation, "value");
      }
    }
    return "";
  }

  static WrapInfo readWrapInfo(AnnotatedElement element) {
    for (final Annotation annotation : element.getDeclaredAnnotations()) {
      if (annotation.annotationType().getName().equals("org.mozilla.gecko.annotation.WrapForJNI")) {
        return new WrapInfo(
            (Boolean) invoke(annotation, "skip"),
            (String) invoke(annotation, "stubName"),
            (String) invoke(annotation, "exceptionMode"),
            (String) invoke(annotation, "calledFrom"),
            (String) invoke(annotation, "dispatchTo"),
            (Boolean) invoke(annotation, "noLiteral"));
      }
    }
    return null;
  }

  private static Object invoke(Annotation annotation, String name) {
    try {
      final Method method = annotation.annotationType().getDeclaredMethod(name);
      method.setAccessible(true);
      return method.invoke(annotation);
    } catch (ReflectiveOperationException e) {
      throw new RuntimeException("Unable to read " + name + " from " + annotation, e);
    }
  }

  @Override
  public boolean equals(Object other) {
    return other instanceof JType && ((JType) other).getName().equals(getName());
  }

  @Override
  public int hashCode() {
    return getName().hashCode();
  }
}
