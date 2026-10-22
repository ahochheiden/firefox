/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

package org.mozilla.gecko.annotationProcessors.model;

import java.util.List;

public interface JType {
  String getName();

  String getSimpleName();

  boolean isPrimitive();

  boolean isArray();

  JType getComponentType();

  boolean isInterface();

  boolean isEnum();

  JType getEnclosingClass();

  JType getSuperclass();

  List<JMember> getDeclaredMembers();

  List<JType> getDeclaredClasses();

  WrapInfo getWrapInfo();

  String getBuildFlag();

  default boolean is(String name) {
    return getName().equals(name);
  }
}
