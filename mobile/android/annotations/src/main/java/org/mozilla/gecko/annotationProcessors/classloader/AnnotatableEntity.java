/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

package org.mozilla.gecko.annotationProcessors.classloader;

import org.mozilla.gecko.annotationProcessors.AnnotationInfo;
import org.mozilla.gecko.annotationProcessors.model.JMember;

/**
 * Union type to hold either a method, field, or ctor. Allows us to iterate "The generatable stuff",
 * despite the fact that such things can be of either flavour.
 */
public class AnnotatableEntity {
  private final JMember mMember;

  /** The annotation information for this entity. */
  public final AnnotationInfo mAnnotationInfo;

  /**
   * Constructor for AnnotatableEntity.
   *
   * @param aObject The member object (method, field, or constructor)
   * @param aAnnotationInfo The annotation information for this entity
   */
  public AnnotatableEntity(JMember aObject, AnnotationInfo aAnnotationInfo) {
    mMember = aObject;
    mAnnotationInfo = aAnnotationInfo;
  }

  public JMember getMember() {
    return mMember;
  }
}
