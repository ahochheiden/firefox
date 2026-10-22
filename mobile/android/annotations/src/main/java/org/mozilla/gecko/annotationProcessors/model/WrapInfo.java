/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

package org.mozilla.gecko.annotationProcessors.model;

public final class WrapInfo {
  public final boolean skip;
  public final String stubName;
  public final String exceptionMode;
  public final String calledFrom;
  public final String dispatchTo;
  public final boolean noLiteral;

  public WrapInfo(
      boolean skip,
      String stubName,
      String exceptionMode,
      String calledFrom,
      String dispatchTo,
      boolean noLiteral) {
    this.skip = skip;
    this.stubName = stubName;
    this.exceptionMode = exceptionMode;
    this.calledFrom = calledFrom;
    this.dispatchTo = dispatchTo;
    this.noLiteral = noLiteral;
  }
}
