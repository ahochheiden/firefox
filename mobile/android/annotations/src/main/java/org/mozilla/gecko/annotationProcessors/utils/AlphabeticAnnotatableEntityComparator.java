/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

package org.mozilla.gecko.annotationProcessors.utils;

import java.util.Comparator;
import org.mozilla.gecko.annotationProcessors.model.JMember;

/** Comparator for sorting annotatable entities alphabetically. */
public class AlphabeticAnnotatableEntityComparator implements Comparator<JMember> {
  @Override
  public int compare(JMember aLhs, JMember aRhs) {
    // Constructors, Methods, Fields.
    boolean lIsConstructor = aLhs.getKind() == JMember.Kind.CONSTRUCTOR;
    boolean rIsConstructor = aRhs.getKind() == JMember.Kind.CONSTRUCTOR;
    boolean lIsMethod = aLhs.getKind() == JMember.Kind.METHOD;
    boolean rIsField = aRhs.getKind() == JMember.Kind.FIELD;

    if (lIsConstructor) {
      if (!rIsConstructor) {
        return -1;
      }
    } else if (lIsMethod) {
      if (rIsConstructor) {
        return 1;
      } else if (rIsField) {
        return -1;
      }
    } else {
      if (!rIsField) {
        return 1;
      }
    }

    // Verify these objects are the same type and cast them.
    if (aLhs.getKind() == JMember.Kind.METHOD) {
      return compareMethods(aLhs, aRhs);
    } else if (aLhs.getKind() == JMember.Kind.FIELD) {
      return compareFields(aLhs, aRhs);
    } else {
      return compareConstructors(aLhs, aRhs);
    }
  }

  private static int compareMethods(JMember aLhs, JMember aRhs) {
    // Initially, attempt to differentiate the methods be name alone..
    String lName = aLhs.getName();
    String rName = aRhs.getName();

    int ret = lName.compareTo(rName);
    if (ret != 0) {
      return ret;
    }

    // The names were the same, so we need to compare signatures to find their uniqueness..
    lName = Utils.getSignature(aLhs);
    rName = Utils.getSignature(aRhs);

    return lName.compareTo(rName);
  }

  private static int compareConstructors(JMember aLhs, JMember aRhs) {
    // The names will be the same, so we need to compare signatures to find their uniqueness..
    String lName = Utils.getSignature(aLhs);
    String rName = Utils.getSignature(aRhs);

    return lName.compareTo(rName);
  }

  private static int compareFields(JMember aLhs, JMember aRhs) {
    // Compare field names..
    String lName = aLhs.getName();
    String rName = aRhs.getName();

    return lName.compareTo(rName);
  }
}
