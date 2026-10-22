/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

package org.mozilla.gecko.annotationProcessors.model;

import java.util.List;

public interface JMember {
  enum Kind {
    METHOD,
    CONSTRUCTOR,
    FIELD
  }

  Kind getKind();

  String getName();

  JType getDeclaringClass();

  List<JType> getParameterTypes();

  JType getType();

  boolean isStatic();

  boolean isFinal();

  boolean isPublic();

  boolean isNative();

  boolean isSynthetic();

  Object getConstantValue();

  WrapInfo getWrapInfo();
}
