/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

package org.mozilla.gecko.annotationProcessors.model;

import java.util.Collections;
import java.util.List;

public final class VoidType implements JType {
  public static final JType INSTANCE = new VoidType();

  private VoidType() {}

  @Override
  public String getName() {
    return "void";
  }

  @Override
  public String getSimpleName() {
    return "void";
  }

  @Override
  public boolean isPrimitive() {
    return true;
  }

  @Override
  public boolean isArray() {
    return false;
  }

  @Override
  public JType getComponentType() {
    return null;
  }

  @Override
  public boolean isInterface() {
    return false;
  }

  @Override
  public boolean isEnum() {
    return false;
  }

  @Override
  public JType getEnclosingClass() {
    return null;
  }

  @Override
  public JType getSuperclass() {
    return null;
  }

  @Override
  public List<JMember> getDeclaredMembers() {
    return Collections.emptyList();
  }

  @Override
  public List<JType> getDeclaredClasses() {
    return Collections.emptyList();
  }

  @Override
  public WrapInfo getWrapInfo() {
    return null;
  }

  @Override
  public String getBuildFlag() {
    return "";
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
